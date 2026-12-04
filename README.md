# sstp2voicevox

SSTP で届いたゴーストの発話を、VOICEVOX の声で読み上げるための道具一式。

    送信側 --SSTP--> sstp2script.py --txt--> script2voicevox.py --wav--> スピーカー
                        txt_queue              voice_queue

## VOICEVOX ENGINE の配置

WSL でこの道具を使う場合、エンジンの導入先は次のどちらかを選べる。

- **Windows 側**：WSL 2 の mirrored mode を使い、Windows 側で起動した
  エンジンに WSL から localhost で接続する
- **WSL 側**：WSL 内にエンジンを導入して起動する

設定と接続確認は [VOICEVOX ENGINE の導入先と接続](#voicevox-engine-の導入先と接続)
を参照。

## sstp2script.py（受信側）

SEND SSTP/1.1 を待ち受ける。Script の中で効くのは \0 と \1 の
キャスティングタグで、スコープごとの発話を平文のテキストファイルに
書き出す。\\ と \% のエスケープは文字に戻す。

    uv run sstp2script.py [--host H] [--port P] [--ssp-port P]
                          [--out DIR] [--main ID] [--sub ID]

- ファイル名は `<uuid>_<modelid>.txt`。`<uuid>` は UUIDv7 で、名前順が
  到着順になる。`<modelid>` は受信側がファイル名に書き込む値で、
  \0 が --main（デフォルト 108、東北きりたん ノーマル）、
  \1 が --sub（デフォルト 3、ずんだもん ノーマル）
- 待ち受けポートは `--port`（既定 9801）、SSP の転送先は
  `127.0.0.1` の `--ssp-port`（既定 9821）。ポートが競合する場合は
  待ち受けポートを調整する。2つのポートには異なる値を指定する
- リクエストをそのまま SSP に転送し、その応答を送信元に返す。
  SEND で Script ヘッダがある場合は、転送とは別に読み上げ用の
  テキストをキューに入れる。合成は後段で行う
- SSP が応答しない場合は、キューに入れたリクエストには 200、
  それ以外には 400 を自前で返す。接続・送信・応答の待ち時間は
  合計2秒で、転送失敗はログに出る。応答の一部を受信した後で
  通信が途切れた場合は、その部分を返して終了する
- 対応するのは空行で終わる1件の SSTP リクエストで、
  keep-alive や SSTP over HTTP の中継には対応しない
- SSP からは中継元が localhost に見える。既定では `--host 0.0.0.0`
  で外部からも受け付けるため、SSP のローカル接続向け制限が
  外部からのリクエストに適用される可能性がある。信頼できない
  送信元からの接続をファイアウォールで制限するか、ローカル利用なら
  `--host 127.0.0.1` を指定する

## script2voicevox.py（変換と再生）

常駐する。2つのキューを名前順に処理し続ける。

    uv run script2voicevox.py [--txt-queue DIR] [--txt-done DIR]
        [--voice-queue DIR] [--voice-done DIR] [--player CMD]
        [--engine URL] [--interval SEC]

- txt_queue の `<uuid>_<modelid>.txt` を文に割り、ファイル名の
  style id で文ごとに合成する。文の区切りは 。、！、？ と、
  「. 」（ピリオドと空白）。まず中間フォルダに合成し、
  全文の合成が成功したら wav を voice_queue へ移す。
  wav は文ごとに新しい UUIDv7 の名前なので、名前順が文の順になる。
  テキストは txt_done へ移す。合成は文の単位で行い、
  長文の一括合成がエンジンのメモリを使い切る事態を避ける
- voice_queue の wav は Windows なら winsound、それ以外なら
  aplay で再生し、voice_done へ移す。--player CMD で外部コマンドを
  指定して上書きできる
- どちらの done でも、名前が重なれば "_" を前に足してずらし、
  既存のファイルはそのまま残す。処理済みのファイルは
  done へ移して残す
- 合成か再生に失敗したら、そのファイルをキューに残したまま
  終了コード 1 で異常終了する。途中で失敗した場合は、
  中間フォルダの wav は破棄され、テキストは txt_queue に残る。
  再実行しても合成済み文が voice_queue に重複しない

合成は VOICEVOX エンジンの HTTP API（デフォルト
http://localhost:50021）で行う。voice-sample.py と同じ
/audio_query → /synthesis の2呼び出し。モデルはエンジン側が
持ち、この道具はテキストを渡して wav を受け取る。
エンジンは合成の時に使い、再生は voice_queue の wav だけで進む。

## voice-sample.py（声の聞き比べ）

エンジン（HTTP API、デフォルト http://localhost:50021）の話者一覧から、
自己紹介のサンプル wav を書く。自己紹介の番号は style id そのもの。
デフォルトの出力先は ./voice_queue で、script2voicevox.py が
そのままの順で再生する。

## ヘルパー

エンジンの周りの小さな道具。パイプライン本体とは独立に使える。
voice-sample.py もこの仲間。配置は、ヘルパーが helper/、
文書が docs/。

- voicevox.sh：テキスト（引数、-f のファイル、標準入力）を
  渡すと、エンジンの2段階 API を中で回して wav を出す。
  出力は -o のファイルか標準出力。-s でスタイル ID、
  --engine で接続先を指定する
- link-run.sh：エディタが入れたエンジンの run を
  engine_manifest.json から探し、カレントディレクトリに
  voicevox-run というシンボリックリンクを作る。エンジン単体を
  どこからでも起動するための足場
- proxy.py：Windows 側で動かし、TCP ポートを同じ番号のまま
  WSL2 へ転送する。デフォルトは 9801（SSTP）と 50021
  （VOICEVOX）で、--port の繰り返しで追加できる。WSL の中で
  待ち受ける sstp2script.py へ外から届けるための足場

## 配置の目安

送信側から届く場所で sstp2script.py を、音を出す機械で
script2voicevox.py を動かす。txt_queue は2者の受け渡し場所で、
同じ機械なら同じフォルダを指せばよい。

## VOICEVOX ENGINE の導入先と接続

### Windows 側に導入する場合

Windows 11 22H2 以降の WSL 2 では、mirrored mode を使うと
WSL から Windows 上のエンジンに IPv4 の localhost で接続できる。
この構成での接続は実機で確認済み。

1. Windows の `%UserProfile%\.wslconfig` に次の設定を追加する。
   既に `[wsl2]` セクションがある場合は、そこに `networkingMode` を
   追加する。

   ```ini
   [wsl2]
   networkingMode=mirrored
   ```

2. 設定を反映するため、PowerShell で `wsl --shutdown` を実行し、
   WSL を再起動する。このコマンドは実行中のすべての WSL
   ディストリビューションを停止する。
3. Windows で VOICEVOX エディタまたはエンジンを起動し、
   WSL から接続を確認する。

   ```bash
   curl -f http://127.0.0.1:50021/speakers
   ```

   話者一覧が返れば接続できている。エンジンのポートが異なる場合は
   ポート番号を変更する。
4. `script2voicevox.py` の接続先に IPv4 の localhost を指定する。

   ```bash
   uv run script2voicevox.py --engine http://127.0.0.1:50021
   ```

mirrored mode の WSL から Windows サーバーへの接続では、
IPv6 の localhost (`::1`) はサポートされていない。
詳細は [Microsoft の WSL ネットワーク説明](https://learn.microsoft.com/en-us/windows/wsl/networking)
と [.wslconfig の説明](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)
を参照。

### WSL 側に導入する場合

WSL 内に VOICEVOX を導入してエンジンを起動し、
`http://localhost:50021` に接続する。導入時に遭遇した問題と
接続確認は [FAQ](docs/FAQ.md) を参照。
エディタが導入したエンジンの単体起動には
[link-run.sh](helper/link-run.sh) も利用できる。

どちらの構成も、上記の接続確認は同じ Windows・WSL 間の話。
別の機器から LAN 経由で SSTP を送る場合は、待ち受けアドレスや
ファイアウォールなどを別途確認する必要がある。

## 制限事項

- Python で実行すると、各キューと done フォルダの既定値は
  カレントディレクトリ基準。PyInstaller などで exe 化した場合は
  exe のあるフォルダ基準に切り替える想定だが、exe 化とその動作は
  未確認。既定値を使う場合は2つの exe を同じフォルダに置き、
  そのフォルダへの書き込み権限を確保する。
- `--out` や `--txt-queue` などで明示的に指定した相対パスは、
  exe 化した場合もカレントディレクトリ基準。
