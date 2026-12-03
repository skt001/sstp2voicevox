# FAQ（deskmini への VOICEVOX 導入で実際に引っ掛かった点）

出典は導入時の記録 install.txt。そのままのエラー文と、どう抜けたかを残す。

## Q. インストーラーが「Command '7z', '7zr', '7za' or '7zz' not found」で止まる

前提チェックで落ちている。展開用の 7z が無い。

```
sudo apt install p7zip
```

これで通る。apt は「Note, selecting '7zip' instead of 'p7zip'」と言って、実際には 7zip パッケージ（26.00）を入れる。それで正しい。

## Q. apt が大量の「自動でインストールされ、もう必要とされていない」パッケージ一覧を出す。不安

今回のインストールとは無関係な、削除候補の表示。7zip の導入自体はそのまま進む。一覧に惑わされて autoremove を実行しないこと（本当に不要かは別途判断する話）。

## Q. インストール中に「Skipped: Command 'update-desktop-database' not found」が出た

デスクトップファイルのデータベース更新を省略したという表示で、導入は最後まで完了する（「All done! VOICEVOX 0.26.3 has been installed」まで行く）。WSL 環境では無害。

## Q. AppImage を起動しても、API サーバーらしく見えない

初回はエディタの GUI 手順が先にある。ウェルカム画面でエンジン本体（約 1.87 GB）のダウンロードを待ち、利用規約への同意などを済ませる。終われば、エディタの起動中はエンジンが localhost:50021 で API を受けている。

確認はこれ。

```
curl http://localhost:50021/speakers
```

話者とスタイルの一覧（JSON）が返れば動いている。

## Q. 合成 API にテキストを直接投げられないのか

投げられない。2段階になっている。

1. POST /audio_query?speaker=<スタイルID> に text を渡してクエリ（JSON）を得る
2. その JSON を POST /synthesis?speaker=<スタイルID> のボディにして wav を得る

speaker は話者番号ではなくスタイル ID。たとえば、ずんだもん ノーマルは 3、東北きりたん ノーマルは 108。ID は /speakers の戻りで引ける（エンジンの版ごとに固定）。

## Q. エンジンのフォルダで「run」と打っても「Command 'run' not found」になる

カレントディレクトリは PATH に入っていないので、相対指定が要る。

```
./run --port 50021
```

エンジンの置き場所は ~/.config/voicevox/vvpp-engines/VOICEVOX_Engine+<エンジンID>/ で、run はその中にある。場所を忘れたらこれで探せる。

```
find ~ -name "engine_manifest.json" 2>/dev/null
```

エディタを閉じていても、この run だけでエンジン単体が起動し、API が使える。

## Q. ./run の起動時に警告が並ぶ。最初の合成だけ少し長い

警告（cpu_num_threads が 0 なので適値にする、CPU affinity はそのまま、GPU が見つからない等）は CPU 実行時の定番で、動作に影響しない。初回の合成は辞書の読み込みなどが入るため、2回目以降より少し長くなる（実測で 9.4 秒対 7.8 秒程度、短文の場合）。
