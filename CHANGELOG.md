# Changelog

## 1.6.0

- 拡張版と MCP 版のパネルに **PL Cut & Export** を追加。アクティブメッシュ
  の評価済み形状をコピーし、任意のボクセルリメッシュ（既定 0.005）の後、
  ワールド Z の PL 平面で Bisect して下側を削除する。切断面は開いたまま保持。
- PL 高さは Z 数値、選択中の閉じたエッジループの平均 Z、または 3D カーソルの
  Z から指定。閉じた境界が 1 本以外の場合や、開いた境界・PL 平面外の境界が
  ある場合は警告し、ループ数、頂点数、最大平面距離を表示して
  `pl_cut_*` カスタムプロパティにも記録する。
- 指定した既存フォルダに `元名_front.obj` を書き出す。オプションで PL 上の
  閉じた境界を OBJ ポリラインとして `元名_pl_loop.obj` に書き出す。
  OBJ はワールド XYZ を使い、同名ファイルは上書きする。
- 両版のオペレーター、切断形状、OBJ、検証結果を確認する統合テストを追加。

## 1.5.0

### 追加

- **ドラフト角度（抜き勾配）の可視化** `Draft Angle (Mold Release)` を追加。
  生成したレリーフ（または任意のアクティブメッシュ）について、型抜き方向に
  対する各面のドラフト角を計算し、面コーナーのカラー属性 `DraftAngle` へ
  色分けして書き込む（緑=十分、黄=閾値すれすれ、赤=閾値未満、
  マゼンタ=マイナス勾配／アンダーカット方向、グレー=対象外）。
  専用の Emission マテリアルで表示するため、ビューポートでそのまま確認できる。
  - 抜き方向: 生成時に保存された投影方向（既定は +Z）を既定とし、
    ±X / ±Y / ±Z への切り替えが可能。
  - 最小ドラフト角（既定 3°）と境界帯（Near Band、既定 2°）を設定可能。
  - 側壁・背面の除外トグル（`ReliefSurface` 頂点グループ外を対象外にする。
    Silhouette の側壁は構造上抜き方向と平行＝勾配 0° のため、既定で除外）。
  - 法線は Corrective Smooth 適用後の評価済みメッシュから取るため、
    表示と実形状が一致する。
  - `Apply Colors` / `Clear` の2オペレーターをパネルに追加。結果の内訳は
    オブジェクトのカスタムプロパティ（`draft_angle_*`）にも記録される。

### 修正

- **保存される深度／ブラー PNG が空（真っ黒）になるバグを修正。**
  `_store_image()` がピクセル書き込み後に `colorspace_settings.name` を
  設定しており、Blender 5.3 ではこの色空間変更がピクセルバッファを破棄して
  いた。色空間設定をピクセル書き込み前へ移動した。拡張版
  `blender_extension/orthographic_relief/core.py` と MCP 版
  `blender_addon/relief_mcp/core.py` の両方に適用。
  あわせて、保存 PNG のピクセル内容（最大値・平均値、Depth と Blurred の
  非同一性）を検証する回帰テストを追加した。

### 削除

- **適応リメッシュ（ReQuad / Adaptive Detail）バックエンドを削除。**
  リメッシュは後工程の Rhinoceros で行う運用に合わせたもの。削除内容:
  - `core.py`: `finalize_adaptive_quad_for_cad()`（約170行）
  - `__init__.py`: オペレーター内の ReQuad 分岐、出力監視タイマー
    （`_watch_adaptive_output` ほか）、`_requad_available()`、
    設定 `quad_backend` / `quad_adaptive_size` / `quad_adaptive_count` /
    `quad_paint_density` / `quad_sharp_angle` / `quad_relax_iterations`、
    パネル内の ReQuad 用 UI とダウンロードリンク
  - テスト `tests/adaptive_remesh_evaluation.py` /
    `tests/installed_adaptive_smoke.py` を削除し、残りのテストから
    バックエンド選択への参照を除去
  - CAD クワッドコピーのバックエンドは Blender 内蔵 QuadriFlow
    （`Create Native CAD Quad Copy`、`quad_remesh_for_cad()`）のみになった。
    これにより、ReQuad 未導入の環境でもパネルがエラー表示にならず、
    そのまま使えるようになった。

### テスト

- 新規 `tests/draft_angle_integration.py`: レリーフ生成 → PNG 内容の回帰
  チェック → ドラフト角の色付け（属性の存在・型・面カテゴリ分布・
  平坦部と急斜面の対比・側壁除外 ON/OFF）→ クリアまでを通しで検証。
- 既存の統合テスト5本（MCP 版生成、拡張版生成＋ライブプレビュー、
  Silhouette 512、1024×512、CAD クワッドコピー）は全て合格を維持。

## 1.4.0

- ライブ 3D プレビューと ReQuad 適応リメッシュバックエンドを追加した
  旧リリース（この版の詳細は Git 履歴と `README.md` を参照）。
