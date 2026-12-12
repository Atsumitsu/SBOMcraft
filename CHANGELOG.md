# 変更履歴 (Changelog)

SBOMcraft のすべての重要な変更はこのファイルに記録されます。
フォーマットは [Keep a Changelog](https://keepachangelog.com/ja/1.0.0/) に基づいています。

---

## [Unreleased]

---
## [v0.7.9.0] - 2026-12-12
### 変更 (Changed)
* **SPDX 3.0.1 変換を、公式の v2.3→v3.0 変換規則に合わせて見直し**
  * Relationship の型を公式の対応表で変換（`DEPENDENCY_OF` 系は from/to を入れ替え、`BUILD_DEPENDENCY_OF` 等は LifecycleScopedRelationship に）
  * `NONE` / `NOASSERTION` を宛先とする関係を `completeness` で出力
  * 外部参照: purl の複数件・comment 付きは externalIdentifier、swid / gitoid / swh、その他は externalRef に出力
  * Agent: メールを externalIdentifier に、種別不明は Agent、supplier の Tool は SoftwareAgent、元の creators をすべて出力
  * 日付（release / built / validUntil）、primaryPackagePurpose、description、sourceInfo、attributionTexts、packageVerificationCode、licenseComments、seeAlsos、licenseListVersion を出力
  * ルート要素を DESCRIBES / documentDescribes から決定（無ければ先頭のパッケージ）
  * 複合ライセンス式の LicenseRef- を simplelicensing_customIdToUri で結び付け
  * 出力しなかった文書直下の項目（snippets / annotations / externalDocumentRefs）をログに表示
  * File / Annotation / Snippet / externalDocumentRefs は未対応のまま

---
## [v0.7.8.0] - 2026-12-04
### 追加 (Added)
* **CISA 2026 検証: ハッシュのアルゴリズム欠落をエラーに**
  * `checksums` の `algorithm` が空・未指定・`NOASSERTION` 等の場合に `ERR_CISA_HASH_ALGORITHM_MISSING`（Error）を報告
* **SPDX 3.0.1 変換の改善**
  * 試験的機能であることは変わりません
  * 変換ロジックを大きく見直し。spdx3-validate,check-jsonschema で検証済
  * 変換手順をspdx3_conversion_guide.mdに整理
  * 変換結果（出力しなかった情報・警告）をログ欄に要約表示
  * 変換ダイアログで、作成者名に `NOASSERTION` / `NONE` を指定できないようにした
---
## [v0.7.7.0] - 2026-12-01

### 追加 (Added)
* **Rlationship編集機能**
  * FileメニューにRelationshipの編集メニューを追加
  * Relationshipの編集ダイアログでD&Dなどで編集可能

---
## [v0.7.6.0] - 2026-11-28

### 追加 (Added)
* **比較結果反映機能**
  * 比較先の情報を比較元に反映する機能。チェックボックスでチェックしたものを反映
  * 反映後は編集中状態になり、メイン画面で保存可能

### 変更 (Changed)
* **比較画面**
  * 新、旧を比較元、比較先に変更
  
---
## [v0.7.5.0] - 2026-11-25

### 追加 (Added)
* **マルチランゲージ対応**
  * 言語表示を日本語と英語に対応。localeフォルダに言語用ファイルを準備

### 変更 (Changed)
* **大規模SBOMに対するValidation Checkの効率化**
  * 100件以上の指摘がある場合はHTMLファイルを生成してブラウザで開くようにした
* **ドキュメント構成の変更**
  * readmeを英語、日本語の両方に対応
  * ドキュメント系はdocsフォルダに集約

## [v0.7.4.0-Unreleased] 

### 変更 (Changed)
* **GUIのモダン化**
  * テーマ：ライト、ダーク

---
## [v0.7.3.0] - 2026-11-21
### 追加 (Added)
* **ドラッグ＆ドロップでの読み込み・比較**
  * 1 ファイルをドロップ: SBOM を開く（SBOM を開いている場合は「新規として開く／現在の SBOM と比較」を確認）
  * 2 ファイルをドロップ: 1 つ目を開き、2 つ目と自動で比較して結果ウィンドウを表示（1 つ目が A・旧、2 つ目が B・新）
  * 3 ファイル以上、.json 以外、フォルダ、処理中のドロップは受け付けずステータスバーに理由を表示
  * メニューの Open 実行中に二重で読み込みが始まらないようにガードを追加

---
## [v0.7.2.0] - 2026-11-19
### 追加 (Added)
* **SBOM 比較機能**
  * File メニューに「別の SBOM と比較...」「保存前の変更を確認（ディスク上のファイルと比較）」を追加
  * 突合キーを選択可能: 自動（purl → 名前）/ SPDXID / 名前+バージョン / 名前のみ / purl のみ
  * 追加・削除・バージョン変更（アップ／ダウン判定）・その他の変更を一覧表示、項目別の差分詳細を表示
  * 要注意の自動検出: 同一バージョンでの checksum 不一致、ライセンス・供給者・取得先の変更
  * 差分の CSV 出力、A ⇄ B 入れ替え、比較する項目の選択
  * 対象は Packages のみ（Relationships / Files 等は今後対応）

---
## [v0.7.1.0] - 2026-11-17

### 追加 (Added)
* **Excel出力、取り込み機能**
  * Packages 配下の情報のみ対応
  * 詳細な利用方法は、excel_integration_guide.md 参照

---
## [v0.7.0.0] - 2026-11-15

### 追加 (Added)
* **編集/保存機能**
  * 編集は Packages 配下のパッケージのみ対応
  * 編集内容を保存、SPDX3.x JSON-LD出力可能

### 変更 (Changed)
* 開発用AI に Claude を利用
* ツリービューを昇順ソートで表示
* ツリービューで簡易キーボード検索
* DetailPanelの項目表示順をある程度固定
* メニューにアイコン追加

---
## [v0.6.4.0] - 2026-10-29

### 追加 (Added)
* SPDX3.x JSON-LDへの変換処理の hasExtractedLicensingInfos 対応

### 変更 (Changed)
* aboutダイアログに表示している「使用しているpackage表記」を現在のものに修正

---
## [v0.6.3.0] - 2026-10-11

### 追加 (Added)
* **SPDX Licenseチェック処理**:
  * SPDX License のダウンロード機能
  * SPDX License との一致性の確認機能
  * チェック結果のCSVダウンロード機能

---
## [v0.6.2.0] - 2026-09-29

### 追加 (Added)
* **SPDX3.0.1 JSON-LDへの変換処理**:
  * 独自エンジンによるSPDX3.0.1 JSON-LD形式への変換機能を試験的に追加

## [v0.6.1.0] - 2026-09-22

### 変更 (Changed)
* **CISA 2026 最小要件適合性チェック**:
  * ハッシュアルゴリズム強度の検証ルール追加 (ERR_CISA_WEAK_HASH_ALGORITHM)
  * エラーログ・レポート画面への修正提案 (fix_suggestion) の追加
  * 署名・暗号検証に関するスコープ注記の明示
  * HTMLレポートの表示拡張

## [v0.6.0.0] - 2026-09-14

### 追加 (Added)
* **CISA 2026 最小要件適合性チェック**:
  * 最新の CISA 2026 規格（23要素）に対応した検証ロジックを実装。
  * `Tool Version`（生成ツールのバージョン情報）、`Generation Context`（ビルドコンテキスト）、`Relationships Coverage`（依存関係グラフの網羅性）の自動検証ルールを追加。
* **リアルタイム検証進捗表示 (`ValidationWorker`)**:
  * `QThread` による非同期バックグラウンド処理を導入。超巨大なSBOMファイル検証時でもUIがフリーズ（応答なし）せず、リアルタイムに進捗状況ログを出力する機能を実装。

### 変更 (Changed)
* **外部ライブラリ依存の整理**:
  * `ntia-conformance-checker` への依存および外部プロセス呼び出しを完全に削除し、O(N) で動作する超高速な自作検証エンジンに一元化。
* **データ未定義値 (`NOASSERTION`, `unknown` 等) の判定平準化**:
  * `Supplier` / `Originator` の未特定判定は厳格に **Error** (不適合) 化。
  * `Hash` および `License` の未特定判定はメタパッケージ等を考慮して **Warning** (警告・適合パス) へ分類整理。
* **ドキュメント更新**:
  * `VALIDATION_RULE.md` を CISA 2026 最新要件およびデータ未定義値の取り扱い方針に合わせて全面改訂。





