# sstp2voicevox

SSTP で届いたゴーストの発話を、VOICEVOX の声で読み上げるための道具一式。

    送信側 --SSTP--> sstp2script.py --txt--> script2voicevox.py --wav--> スピーカー
                        txt_queue              voice_queue

## sstp2script.py（受信側）

SEND SSTP/1.1 を待ち受ける。Script の中で効くのは \0 と \1 の
キャスティングタグで、スコープごとの発話を平文のテキストファイルに
書き出す。\\ と \% のエスケープは文字に戻す。

    uv run sstp2script.py [--host H] [--port P] [--out DIR]
                          [--main ID] [--sub ID]

- ファイル名は <uuid>_<modelid>.txt。<uuid> は UUIDv7 で、名前順が
  到着順になる。<modelid> は受信側がファイル名に書き込む値で、
  \0 が --main（デフォルト 108、東北きりたん ノーマル）、
  \1 が --sub（デフォルト 3、ずんだもん ノーマル）
- 受け付けるのは SEND で Script ヘッダのあるリクエスト。
  ファイルがキューに入った時点で 200 を返す。合成は後段の仕事で、
  応答はキュー投入と同時に返る
- それ以外のリクエストには 400 を返す

## script2voicevox.py（変換と再生）

常駐する。2つのキューを名前順に処理し続ける。

    uv run script2voicevox.py [--txt-queue DIR] [--txt-done DIR]
        [--voice-queue DIR] [--voice-done DIR] [--player CMD]
        [--engine URL] [--interval SEC]

- txt_queue の <uuid>_<modelid>.txt を文に割り、ファイル名の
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

## 制限事項

- Python で実行すると、各キューと done フォルダの既定値は
  カレントディレクトリ基準。PyInstaller などで exe 化した場合は
  exe のあるフォルダ基準に切り替える想定だが、exe 化とその動作は
  未確認。既定値を使う場合は2つの exe を同じフォルダに置き、
  そのフォルダへの書き込み権限を確保する。
- `--out` や `--txt-queue` などで明示的に指定した相対パスは、
  exe 化した場合もカレントディレクトリ基準。
