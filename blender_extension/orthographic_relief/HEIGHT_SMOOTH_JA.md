# 高さ方向スムージング（試作 1.6.1）

3Dビューの Nパネル → Relief → Depth Image で
Edge-Preserving Height Smooth をオンにして Generate Relief を実行します。
初期状態はオフで、オフに戻すと従来の処理を使用します。

- Radius (px): 高さをならす範囲。出力解像度でのピクセル数です。初期値 1.5。
- Protect Height Jumps (%): この割合以上の高さ差は混ぜません。
  Relief Height に対する割合で、値を下げるほど細かい段差を残しやすくなります。初期値 4。
- Strength: ならした結果をどの程度反映するか。初期値 0.70。

オンのときは従来の Gaussian Blur と Corrective Smooth を使わず、
投影方向の高さだけを調整します。投影面上の位置と輪郭マスクは変えません。
Live 3D Preview は確認用の低解像度なので、細かな面は本生成後にご確認ください。
面数は Resolution で決まり、スムージング単体では面数や元の細部は増えません。
