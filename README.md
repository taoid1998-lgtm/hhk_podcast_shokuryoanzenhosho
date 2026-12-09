# 食料安全保障ニュース｜音声配信

Notion「食料安全保障ニュース」DBの原稿を、VOICEVOX で読み上げて Podcast（GitHub Pages＋RSS）として配信する。

設計の正本は Notion「音声配信設計」。このリポジトリはその後工程（音声化・検品・公開・配信URLの書き戻し）を担う。

## 毎朝の流れ（`.github/workflows/daily.yml`）

日本時間 6:47・8:47・11:47 に前日分を確認する。

1. Notion から対象日の原稿・概要欄を取得（状態が `completed` でなければ次の回で再確認。11:47 でも未完成なら失敗＝GitHubからメール）
2. 原稿の検品：ニュース数の一致、本文・冒頭・結びの欠落、概要欄と出典URL、音声に残るURL・記号、今日の一件の期限
3. VOICEVOX で読み上げ（読み辞書を適用）→ 間を入れて連結 → −16 LUFS にそろえて 64kbps MP3
4. 音声の検品：長さ（4〜15分）、3秒以上の無音
5. `PUBLISH_ENABLED=true` のときだけ公開：GitHub Pages に MP3・RSS・各回ページを置き、開けることを確かめてから Notion の「配信URL」に書き戻す
6. 公開しない（false の）ときは、試作MP3・読み検査表（reading.md）・検品結果（report.md）を Actions の Artifacts に残す

二重公開は、台帳（`data/ledger.json`）と Notion の「配信URL」の両方で防ぐ。

## 最初に必要な設定（GitHub の Settings）

| 設定 | 場所 | 値 |
| --- | --- | --- |
| Notion のトークン | Secrets and variables → Actions → Secrets | `NOTION_TOKEN`（Notionインテグレーションを作り、ニュースDBに接続） |
| 公開スイッチ | Secrets and variables → Actions → Variables | `PUBLISH_ENABLED` = `false`（ゲートB承認後に `true`） |
| VOICEVOX 利用規約 | Secrets and variables → Actions → Variables | 規約を読んで同意したら `VOICEVOX_TERMS_ACCEPTED` = `true` |
| Pages | Pages → Build and deployment → Source | GitHub Actions |

VOICEVOX の規約：音声モデル（https://github.com/VOICEVOX/voicevox_vvm の README）と ONNX Runtime。
公開時は「VOICEVOX:話者名」のクレジットを概要欄・各回ページ・番組説明に自動で入れる。

## 手で動かす（Actions → 各ワークフロー → Run workflow）

- **声のサンプル生成**：候補10話者で冒頭＋ニュース1本。既定は保存済みの11月13日分なので Notion 設定前でも動く。Artifacts の `samples/` を試聴して、`config.yaml` の `voice` を決める
- **毎朝の音声配信**：対象日を入れれば過去の原稿で試作できる。`fixture` をオンにすると Notion なしで11月13日分を通しで作る
- **テスト**：push のたびに自動。読み検査表を実行結果の Summary に出す

## よく触る場所

| やりたいこと | ファイル |
| --- | --- |
| 読み間違いを直す | `data/reading_dict.csv` に1行（表記,カタカナ,アクセント位置,品詞,優先度,メモ）。効かないときは優先度を上げる |
| 声・速さ・間 | `config.yaml` の `voice`・`pauses` |
| 番組名・説明・カバー | `config.yaml` の `show`、`assets/cover.png` |

## ローカルで動かす

```bash
pip install -r requirements.txt pytest
python -m pytest -q
python -m fsn episode --date 2026-11-13 --fixture tests/fixtures/2026-11-13.json --engine fake --out out
```
