目的: 写真またはドキュメント(PDF/テキスト) + 目的(用途) から BGM を生成し、再生/ダウンロードできるWebアプリ

生成エンジン: ACE-Step v1.5 の REST API

job作成: POST /v1/music/generate

状態取得: GET /v1/jobs/{job_id}

status: queued/running/succeeded/failed

MVPスコープ:

Next.js フロント: アップロード(画像/PDF/txt) + 目的入力 + 生成ボタン + 進捗表示 + 再生

FastAPI バックエンド:

アップロード受領→一時保存

抽出: PDFはテキスト抽出 / 画像は簡易caption（MVPはダミーでOK）

Music Brief生成（ルールベースでOK）

ACE-Stepへ投げ job_id を返す

pollingして完了したら音源URL(or base64)を返す

docker compose で next+api が起動する

受け入れ基準:

docker compose up で起動し、ブラウザで操作できる

60秒BGMを生成でき、音声が再生できる（最低1フォーマット）

job が failed の時はUIでエラー表示

生成中は queued/running をUI表示

※ACE-Step APIの非同期仕様（/v1/music/generate → /v1/jobs/{job_id}）はここに準拠。