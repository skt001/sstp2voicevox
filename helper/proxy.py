import argparse
import asyncio
import ipaddress
import logging
import socket
import subprocess

# ==========================================
# ログ設定
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

log = logging.getLogger("tcp-forwarder")

BUFFER_SIZE = 65536

# デフォルトで待ち受けるポート
#   9801  = SSTP（WSL側の sstp2script.py）
#   50021 = VOICEVOX エンジン
# 追加分は --port を繰り返して指定する（何個でも）。
DEFAULT_PORTS = [9801, 50021]


# ==========================================
# 引数
# ==========================================

def port_number(text):
    try:
        port = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"ポート番号ではありません: {text!r}"
        )

    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(
            f"ポート番号は1〜65535です: {port}"
        )

    return port


def parse_ports(argv=None):
    parser = argparse.ArgumentParser(
        description="Windows -> WSL2 TCPフォワーダー"
    )
    parser.add_argument(
        "--port",
        type=port_number,
        action="append",
        default=[],
        metavar="PORT",
        help="待ち受けるポートを追加（繰り返し指定可）",
    )
    args = parser.parse_args(argv)

    # デフォルトに、指定された分を重複なしで追加
    ports = list(DEFAULT_PORTS)
    for port in args.port:
        if port not in ports:
            ports.append(port)

    return ports


# ==========================================
# WSL2 IPアドレス取得
# ==========================================

def get_wsl_ip():
    result = subprocess.run(
        ["wsl.exe", "hostname", "-I"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=True,
    )

    for item in result.stdout.split():
        try:
            addr = ipaddress.ip_address(item)
            if isinstance(addr, ipaddress.IPv4Address):
                if not addr.is_loopback and not addr.is_unspecified:
                    return str(addr)
        except ValueError:
            continue

    raise RuntimeError(
        f"有効なWSL2 IPv4アドレスがありません: {result.stdout!r}"
    )


class WSLAddress:
    def __init__(self):
        self.ip = None
        self.lock = asyncio.Lock()

    async def refresh(self):
        async with self.lock:
            new_ip = await asyncio.to_thread(get_wsl_ip)

            if new_ip != self.ip:
                if self.ip is None:
                    log.info("WSL2 IP取得: %s", new_ip)
                else:
                    log.info(
                        "WSL2 IP変更: %s -> %s",
                        self.ip,
                        new_ip,
                    )

                self.ip = new_ip

            return self.ip


# ==========================================
# TCP双方向転送
# ==========================================

async def relay(reader, writer):
    try:
        while True:
            data = await reader.read(BUFFER_SIZE)

            if not data:
                break

            writer.write(data)
            await writer.drain()

    except (ConnectionError, OSError):
        pass

    finally:
        try:
            if writer.can_write_eof():
                writer.write_eof()
                await writer.drain()
        except (ConnectionError, OSError):
            pass


# ==========================================
# クライアント処理
# ==========================================

async def handle_client(reader, writer, wsl_address, active):
    peer = writer.get_extra_info("peername")
    local = writer.get_extra_info("sockname")
    port = local[1]

    wsl_writer = None

    active.add(writer)

    log.info("接続: %s -> TCP/%d", peer, port)

    try:
        # 接続ごとにWSL2 IPを確認
        wsl_ip = await wsl_address.refresh()

        # 接続先は受信したポートと同じ
        wsl_reader, wsl_writer = await asyncio.open_connection(
            wsl_ip,
            port,
        )

        active.add(wsl_writer)

        log.info(
            "転送先接続成功: %s:%d",
            wsl_ip,
            port,
        )

        # 双方向転送
        await asyncio.gather(
            relay(reader, wsl_writer),
            relay(wsl_reader, writer),
        )

    except asyncio.CancelledError:
        raise

    except Exception as e:
        log.error(
            "接続エラー: %s TCP/%d : %s",
            peer,
            port,
            e,
        )

    finally:
        for w in (writer, wsl_writer):
            if w is not None:
                active.discard(w)
                w.close()

                try:
                    await w.wait_closed()
                except (ConnectionError, OSError):
                    pass

        log.info("切断: %s TCP/%d", peer, port)


# ==========================================
# 指定ポート待ち受け
# ==========================================

async def start_servers(wsl_address, active, ports):
    servers = []

    for port in ports:
        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        )

        try:
            sock.setblocking(False)

            # Windowsの全IPv4インターフェース
            sock.bind(("0.0.0.0", port))
            sock.listen(socket.SOMAXCONN)

            server = await asyncio.start_server(
                lambda r, w: handle_client(
                    r, w, wsl_address, active
                ),
                sock=sock,
            )

            servers.append(server)
            log.info("待受開始: TCP/%d", port)

        except OSError as e:
            # 使用中など。そのポートだけ諦めて続ける
            log.error("待受失敗: TCP/%d : %s", port, e)
            sock.close()

    return servers


# ==========================================
# メイン
# ==========================================

async def main():
    ports = parse_ports()

    log.info("TCPフォワーダー起動")
    log.info("待ち受けポート: %s", ports)

    wsl_address = WSLAddress()
    active = set()

    try:
        # 起動時にWSL2 IP取得
        await wsl_address.refresh()

    except Exception as e:
        log.error("WSL2 IP取得失敗: %s", e)
        return

    servers = await start_servers(
        wsl_address,
        active,
        ports,
    )

    if not servers:
        log.error("待ち受け可能なポートがありません")
        return

    log.info("TCPフォワーダー稼働中")

    try:
        await asyncio.gather(
            *(server.serve_forever() for server in servers)
        )

    except asyncio.CancelledError:
        pass

    finally:
        log.info("終了処理開始")

        for server in servers:
            server.close()

        await asyncio.gather(
            *(server.wait_closed() for server in servers),
            return_exceptions=True,
        )

        for writer in list(active):
            writer.close()

        await asyncio.gather(
            *(writer.wait_closed() for writer in list(active)),
            return_exceptions=True,
        )

        log.info("TCPフォワーダー終了")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Ctrl+Cで終了")
