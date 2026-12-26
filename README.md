# ComfyUI-WorkflowDispatcher

既存のワークフローに **Workflow Dispatcher** を挿入すると、実行時に外部アプリの指示を投入順に最大1件取り出し、MODEL・CLIP・プロンプト・JPEGの保存先を切り替えます。指示がなければ通常生成を続けます。画像生成の開始はComfyUI側で行います。

## 接続

このフォルダーを ComfyUI の `custom_nodes` に置き、直下保存に対応した GM Image Saver または Pillow Image Saver とともに読み込みます。Dispatcher は Python 標準ライブラリで動作します。

1. LoRA 適用前後の MODEL を `model_before_lora` と `model_after_lora` に接続します。CLIP を使う場合は `clip_before_lora` と `clip_after_lora` に適用前後の CLIP を接続します。CLIP が共通なら両方に同じ出力を接続できます。
2. 通常のプロンプト、LoRA の追加語句、通常の保存先をそれぞれ `prompt`、`lora_prompt`、`output_folder` に接続します。追加語句がなければ空文字列を渡します。
3. 出力の `model` をサンプラーへ、`prompt` を生成用テキスト入力へ接続します。CLIP を使う構成では `clip` を各テキストエンコーダーへ接続します。
4. `output_folder` を **GM Image JPEG Save** または **Pillow Image JPEG Save** の `output_dir` へ接続します。指示からファイル名も指定する場合は、両ノードの `filename` 同士を接続します。

CLIP を使わないワークフローでは、CLIP の入出力を未接続のまま使えます。入力はそれぞれ任意で、選択された側の入力が未接続なら `clip` 出力は `None` になります。

通常生成では適用後の組を使い、通常のプロンプトに追加語句を連結します。指示生成では次の2項目を指示ごとに指定できます。省略時はノードの各設定に従い、どちらも初期値は `true` です。

| JSON項目 | `true` | `false` |
| --- | --- | --- |
| `apply_lora` | 適用後の組を使い、追加語句を連結 | 適用前の組と指示プロンプトのみを使用 |
| `direct_output` | 指定フォルダー直下に保存 | 指定先に Image Saver のディレクトリ構成を適用 |

## 指示を発行する

このフォルダーから Python で次の例を実行すると、`data/` に1件投入できます。呼び出し元のアプリからは、同じ `publish` 関数の第2引数に、稼働中のノードの `data` フォルダーを指定できます。

```python
from instruction_queue import publish

publish({
    "prompt": "a garden in morning light",
    "output_folder": "D:/Novel/第1話/images",
    "filename": "Scene01",
    "apply_lora": False,
    "direct_output": True,
})
```

`prompt` と `output_folder` は必須です。保存先には ComfyUI の実行環境で有効な絶対パスを使います。`*D:/Novel/第1話/images` のような先頭の `*` でも直下保存を指定できます。優先順位は明示した `direct_output`、先頭の `*`、UI設定の順です。

`filename` は任意です。上の例では `Scene01_0001.jpg`、`Scene01_0002.jpg` のように、指定名に Image Saver が連番を付けます。既存ファイルがあれば続きの番号を使います。通常生成、項目の省略、`null`、空欄の場合は `filename` 出力が `None` になり、Image Saver の接頭辞・ラベル・日付設定で命名します。

他言語から発行する場合は[基本設計書の第5章](spec/ComfyUI_WorkflowDispatcher_BasicDesign.md)の指示ファイル名・排他・公開手順に従ってください。指示は後続へ渡す直前に削除されます。その後の生成や保存が失敗した場合は再投入が必要です。

ライセンスは [GPL-3.0-only](LICENSE) です。
