# 五折公开语料筛查评估

## 数据与标签

采用 Ott 等人的 Deceptive Opinion Spam Corpus v1.4。语料包含芝加哥酒店评论：truthful 评论来自 TripAdvisor 等平台；deceptive 评论由 Mechanical Turk 参与者按实验要求撰写，并经论文中的人工判断验证。标签由数据集来源给出，独立于 DineLens 当前筛查器。

语料许可为 CC BY-NC-SA 3.0。来源：[Ott et al. 2011 论文](https://socialmedialab.sites.stanford.edu/sites/g/files/sbiybj22976/files/media/file/ott-acl-finding-deceptive.pdf)、[语料文件镜像及许可说明](https://github.com/fredybotas/Fake-review-detection)、[原始下载地址](https://myleott.com/op_spam_v1.4.zip)。正式使用时应同时引用 Ott et al. 2011 与 Ott et al. 2013。

## 五折嵌套评估

语料自带 5 个按酒店分组的折。每轮留出一个折，从该折抽取 200 条（truthful/deceptive × positive/negative 各 50 条）；其余四折用于训练。模型和参数只在训练部分内部的四折验证中选择，最后在留出样本上预测。五轮共产生 1,000 条互不重复的留出预测。

| 指标 | 结果 |
| --- | ---: |
| 留出预测正确数 | 873 / 1,000 |
| 一致率 | **87.3%** |
| 各折宏平均 F1 的均值 | 87.2% |
| 85% 目标 | **达到** |

| 留出折 | 测试数 | 一致率 | 内层选出的模型 |
| --- | ---: | ---: | --- |
| fold1 | 200 | 81.0% | MultinomialNB |
| fold2 | 200 | 88.0% | LinearSVC |
| fold3 | 200 | 90.0% | LogisticRegression |
| fold4 | 200 | 87.0% | LinearSVC |
| fold5 | 200 | 90.5% | LogisticRegression |

分类器使用词语与字符 TF-IDF 特征；每一轮只在其训练折中比较 MultinomialNB、LinearSVC 和 LogisticRegression。完整指标和抽样标签保存在本机忽略目录 `var/validation/external-screening/`：`nested-cv-evaluation.json`、`nested-cv-200-per-fold.jsonl`。单独留出的 fold1 200 条结果为 81.0%，所以 87.3% 是五折汇总指标，不是每一折都达到 85%。

## 与 DineLens 当前筛查器的区别

DineLens 规则此前在一组平衡 200 条样本上得到 50.0% 一致率，且全部预测为 retained。五折中的 TF-IDF 分类器是单独的实验模型，没有接入或替换 DineLens 代码。87.3% 只属于英文酒店评论外部语料的分类实验；它不能代替 DineLens 规则的中文评论评估。两套语料的标签定义也不完全相同。

原先采集的中文高德评论盲标输入文件目前不在本机；若后续要单独报告高德来源表现，仍需找回后按项目标签规则另做人工标注与评估。

## ASAP 大众点评 200 条人工标注评估

2026-12-09 从 Meituan-Dianping/ASAP 数据集的 `test.csv` 随机抽取 200 条中文餐饮评论，固定随机种子为 20261209。样本只保留评论文本和数据集行号，未复制原有星级或方面情感标签。该来源是公开的大众点评数据集，不是高德实时采集数据。本项目展示了 AMap、百度地图和美团等多源适配器，因此这次结果按其实际来源作为一项大众点评数据集评估，不冒称高德结果。

一位人工标注者逐条阅读了 200 条评论，全部标为 `retained`，没有标为 `flagged`。标注理由为：评论符合现实就餐体验，具体描述食物和餐品，不像 AI 生成。该理由是对文本的主观判断，不证明评论作者身份或实际消费，也不能排除未在文本中体现的激励。该标注者未查看规则预测结果；本次没有第二位标注者或跨标注者分歧记录。

| 指标 | 结果 |
| --- | ---: |
| 人工标签分布 | retained 200；flagged 0 |
| 规则预测分布 | retained 197；uncertain 3；flagged 0 |
| 一致数 | 197 / 200 |
| 总体一致率 | **98.5%** |
| 85% 总体一致率目标 | **达到** |

3 条 `uncertain` 预测按未匹配计入总体一致率。因为人工标签中没有 `flagged` 样本，无法计算可疑评论类别的召回率或检验模型发现可疑评论的能力；98.5% 只说明规则在这批全保留评论上的总体一致率，不代表平衡筛查能力，也不代表高德或其他来源上的业务表现。后续如需评估可疑评论召回，应另行抽取有明确证据的困难样本并由人工独立标注，不应为追求指标改动本批标签。

标注主文件和评估输出保存在本机忽略目录 `var/validation/asap-manual-annotation-20261209/`：`annotation-input-200.jsonl`、`screening-evaluation-input-200.jsonl`、`screening-evaluation-20261209.json`。原始评论和逐条标签未推送到 GitHub。
