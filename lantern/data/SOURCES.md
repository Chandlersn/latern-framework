# 实验数据来源

本目录保存二十一份公开数据原件。读取、分区、字段重命名和筛选由 Python 程序在内存中完成。校验值为原文件 SHA-256。

## Dry_Bean_Dataset.arff

Koklu, M. and Ozkan, I. A. (2020). [Dry Bean](https://doi.org/10.24432/C50S4B). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/602/dry+bean+dataset) · [原始压缩包](https://archive.ics.uci.edu/static/public/602/dry+bean+dataset.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。13,611 条记录，使用 16 个形态输入和末列豆类名称。按[条件精简检验约定](../studies/protocols/CONDITIONS_PROTOCOL.md)在内存中划分。

`b2a4a76a2aedfb8ed415adfc1bfc70b5f202cb00cb72e500766e364c14834014`

## winequality-white.csv

Cortez, P., Cerdeira, A., Almeida, F., Matos, T., and Reis, J. (2009). [Wine Quality](https://doi.org/10.24432/C56S3T). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/186/wine+quality) · [原始压缩包](https://archive.ics.uci.edu/static/public/186/wine+quality.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。4,898 条白葡萄酒记录，使用 11 个数值输入和质量评分。按[同一约定](../studies/protocols/CONDITIONS_PROTOCOL.md)在内存中划分。

`76c3f809815c17c07212622f776311faeb31e87610d52c26d87d6e361b169836`

## HTRU_2.csv

Lyon, R. (2015). [HTRU2](https://doi.org/10.24432/C5DK6R). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/372/htru2) · [原始压缩包](https://archive.ics.uci.edu/static/public/372/htru2.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。17,898 条脉冲星候选记录，使用 8 个输入和末列类别。按[递归检验约定](../studies/protocols/RECURSION_PROTOCOL.md)在内存中划分。

`b13b4d8929e96ecd196e464c1c8a454c3ac2ffa631015f6388957531a9923f59`

## Rice_Cammeo_Osmancik.arff

[Rice (Cammeo and Osmancik)](https://doi.org/10.24432/C5MW4Z). (2019). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/545/rice+cammeo+and+osmancik) · [原始压缩包](https://archive.ics.uci.edu/static/public/545/rice+cammeo+and+osmancik.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。读取 `@DATA` 后的 3,810 条记录，使用 7 个形态输入和末列类别。按[同一约定](../studies/protocols/RECURSION_PROTOCOL.md)在内存中划分。

`1af97883100c89de2ea2972f7a28d428f4f1c14711a61defc0b0569e9eb65665`

## magic04.data

Bock, R. (2004). [MAGIC Gamma Telescope](https://doi.org/10.24432/C52C8B). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/159/magic+gamma+telescope) · [原始压缩包](https://archive.ics.uci.edu/static/public/159/magic+gamma+telescope.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留模拟观测的 10 个数值字段与最后一列标签。按[交互检验约定](../studies/protocols/INTERACTION_PROTOCOL.md)在内存去重和划分。

`e9314b7ebd4b4b59a3b3d65f7316663963777b16a46786877651dbbaa640b36a`

## pendigits.tra 与 pendigits.tes

Alpaydin, E. & Alimoglu, F. (1996). [Pen-Based Recognition of Handwritten Digits](https://doi.org/10.24432/C5MG6K). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/81/pen+based+recognition+of+handwritten+digits) · [原始压缩包](https://archive.ics.uci.edu/static/public/81/pen+based+recognition+of+handwritten+digits.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留 16 个坐标数值与末列标签，保留原文件的训练和测试分工。去重后从训练文件取参考和校准资料。

- `pendigits.tra`，`e2b9eb9f0d0467e2b64a4816a3420edf2b8043447576f4b84337aba44a9f97d3`
- `pendigits.tes`，`8bd03229c5c5291fefe43e45465dd948d2645bf23328b9d993e0b777666b2015`

## data_banknote_authentication.txt

Lohweg, V. (2012). [Banknote Authentication](https://doi.org/10.24432/C55P57). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/267/banknote+authentication) · [原始压缩包](https://archive.ics.uci.edu/static/public/267/banknote+authentication.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留四项数值特征与末列标签。按[多数票的检验约定](../studies/protocols/MAJORITY_PROTOCOL.md)在内存去重并划分。

`d0539aaed2139ba7a587b3e34fb345ce503ff7d5d33dbf9912d8e195ce425cb9`

## sensor_readings_24.data

Freire, A., Veloso, M., & Barreto, G. (2009). [Wall-Following Robot Navigation Data](https://doi.org/10.24432/C57C8W). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/194/wall+following+robot+navigation+data) · [原始压缩包](https://archive.ics.uci.edu/static/public/194/wall+following+robot+navigation+data.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留原始 24 个传感器文件，最后一列为行动类别。按[复查预算的检验约定](../studies/protocols/BUDGET_PROTOCOL.md)去重和划分。

`6e9728dedef8b35e31ba0be11aea85aa53bd248ab33652777df81b95a4cc8c00`

## sat.trn 与 sat.tst

Srinivasan, A. (1993). [Statlog (Landsat Satellite)](https://doi.org/10.24432/C55887). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/146/statlog+landsat+satellite) · [原始压缩包](https://archive.ics.uci.edu/static/public/146/statlog+landsat+satellite.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留两份原件。每条含一个 3×3 邻域内四个波段的共 36 项输入，最后一列为类别。训练文件划分为参考、校准两份。测试文件独立去重并排除与训练文件重叠的输入。

- `sat.trn`，`e896dc88a960fa2404160fc4c3cb3dc53fcf4afd80ba920bf2d261bd42d12613`
- `sat.tst`，`4b9167b8a92baafafed7c8809aef86d0683a5e685c19d98d119fa6974f0f2479`

## ionosphere.data

Sigillito, V., Wing, S., Hutton, L., & Baker, K. (1989). [Ionosphere](https://doi.org/10.24432/C5W01B). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/52/ionosphere) · [原始压缩包](https://archive.ics.uci.edu/static/public/52/ionosphere.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留原始文件。最后一列为类别，前 34 列保持原序。

`46d52186b84e20be52918adb93e8fb9926b34795ff7504c24350ae0616a04bbd`

## segmentation.data 与 segmentation.test

[Image Segmentation](https://doi.org/10.24432/C5GP4N) (1990). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/50/image+segmentation) · [原始压缩包](https://archive.ics.uci.edu/static/public/50/image+segmentation.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。原样保留两个文件。去掉说明和表头后，以第一列为目标，余下 19 列为数值特征。按两个文件的分工建参考表并检验，图块来自七张室外图像。

- `segmentation.data`，210 条，`ed5b5aee8081bbe875357149f73f50d7085e22cc0897f5b52eb7b52fea969a5b`
- `segmentation.test`，2,100 条，`2e9e966479d54c6aaec309059376dd9c89c1b46bf3a23aceeefb36d20d93a189`

## wine.data

Aeberhard, S. & Forina, M. (1992). [Wine](https://doi.org/10.24432/C5PC7J). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/109/wine) · [原始压缩包](https://archive.ics.uci.edu/static/public/109/wine.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留原始数据文件。检验时将第一列品种作为目标，其余 13 列作为观察。

`6be6b1203f3d51df0b553a70e57b8a723cd405683958204f96d23d7cd6aea659`

## glass.data

German, B. (1987). [Glass Identification](https://doi.org/10.24432/C5WW2P). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/42/glass+identification) · [原始压缩包](https://archive.ics.uci.edu/static/public/42/glass+identification.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。保留原始数据文件。检验时排除首列编号，末列玻璃类型作为目标，其余 9 列作为观察。

`dd67373f4baf2807345df02cbfef2093d342e61ad0d82a4fb79af43ef8ce449d`

## zoo.data

Forsyth, R. (1990). [Zoo](https://doi.org/10.24432/C5R59V). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/111/zoo) · [原始压缩包](https://archive.ics.uci.edu/static/public/111/zoo.zip) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。UCI 标注为人工构造的分类表。保留原始数据文件。检验时排除动物名，末列类别作为目标，其余 16 列作为观察。

`cddc71c26ab9bc82795b8f4ff114cade41885d92720c6af29ffb69bcf73f0315`

## balance-scale.data

Siegler, R. (1976). [Balance Scale](https://doi.org/10.24432/C5488X). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/12/balance+scale)及[原始文件](https://archive.ics.uci.edu/ml/machine-learning-databases/balance-scale/balance-scale.data)。许可为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。这是依据规则生成的 625 个情形。第五轮保留文件中的三类标签，重命名四个输入字段，将左右互换的情形分到同一组。

`5611187ef7345d807aa8ae22615945ade52a190537c0b1434bd44c3e877c5bb4`

## penguins.csv

Horst AM, Hill AP, Gorman KB (2020). [palmerpenguins](https://allisonhorst.github.io/palmerpenguins/). Palmer Station LTER 和 Kristen Gorman 提供原始数据。项目采用 [CC0](https://creativecommons.org/publicdomain/zero/1.0/) 发布数据。[数据文件](https://raw.githubusercontent.com/allisonhorst/palmerpenguins/main/inst/extdata/penguins.csv)及[字段和原始研究](https://allisonhorst.github.io/palmerpenguins/reference/penguins.html)。

`f204db2c753b0937caac3cb35258562c14f073e4bbc76be24b4c51ce22767a93`

## bezdekIris.data

Fisher, R. (1936). [Iris](https://doi.org/10.24432/C56C76). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/53/iris)及[原始文件](https://archive.ics.uci.edu/ml/machine-learning-databases/iris/bezdekIris.data)。许可为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。

`0fed2a99db77ec533a62dc66894d3ec6df3b58b6a8f3cf4a6b47e4086b7f97dc`

## seeds_dataset.txt

Charytanowicz, M., Niewczas, J., Kulczycki, P., Kowalski, P., & Lukasik, S. (2010). [Seeds](https://doi.org/10.24432/C5H30K). UCI Machine Learning Repository. [数据说明](https://archive.ics.uci.edu/dataset/236/seeds)及[原始文件](https://archive.ics.uci.edu/ml/machine-learning-databases/00236/seeds_dataset.txt)。许可为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。

`1f3f83c0d8485ae9148061389d19628607e3f5660e3d6f40ec9102fb398bb12f`
