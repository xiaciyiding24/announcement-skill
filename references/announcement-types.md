# 公告类型与机构分类总表

25 类机构分类，内置 93 套公告模板，覆盖 74 类公告，按机构类型分组。每套对应 `templates/<机构>-<类型>.json`。模板 ID 命名规则：`<机构>-<类型>`。

## 一、上市公司类（listed-company）

| 模板 ID | 公告类型 | 必备字段 | 说明 |
|---------|---------|---------|------|
| listed-company-annual-report | 年度报告 | 公司名/证券代码/报告期/财务数据/董事会/监事会/重要事项 | 证监会规范围定格式 |
| listed-company-interim-report | 半年度报告 | 同上 | |
| listed-company-quarterly-report | 季度报告 | 公司名/证券代码/报告期/财务数据 | Q1/Q3 简版 |
| listed-company-performance-forecast | 业绩预告 | 公司名/代码/报告期/业绩区间/变动原因 | 1月底/7月底前 |
| listed-company-performance-express | 业绩快报 | 公司名/代码/报告期/主要财务数据 | |
| listed-company-board-resolution | 董事会决议公告 | 公司名/会议时间/参会人/议案/表决结果 | |
| listed-company-supervisor-resolution | 监事会决议公告 | 同上 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-shareholders-meeting-notice | 召开股东大会通知 | 公司名/会议时间/地点/股权登记日/议程/网络投票 | |
| listed-company-shareholders-meeting-resolution | 股东大会决议公告 | 公司名/会议情况/议案表决结果 | |
| listed-company-dividend | 分红派息实施公告 | 公司名/代码/每股分红/股权登记日/除权除息日 | |
| listed-company-major-asset-restructuring | 重大资产重组公告 | 公司名/交易对方/标的资产/交易金额/预案 | |
| listed-company-related-party-transaction | 关联交易公告 | 公司名/关联方/交易内容/金额/定价依据 | |
| listed-company-external-guarantee | 对外担保公告 | 公司名/被担保方/担保金额/期限/反担保 | |
| listed-company-external-investment | 对外投资公告 | 公司名/投资标的/金额/持股比例 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-shareholding-change | 增减持公告 | 公司名/变动人/变动比例/变动后持股 | 股东/董监高 |
| listed-company-equity-incentive | 股权激励公告 | 公司名/激励方式/数量/行权价格/对象 | |
| listed-company-executive-change | 高管变动公告 | 公司名/变动人/职务/原因 | |
| listed-company-prospectus | 招股说明书 | 公司名/保荐人/募资用途/风险因素 | IPO |
| listed-company-listing-announcement | 上市公告书 | 公司名/上市地点/上市日期/发行价 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-acquisition-report | 收购报告书 | 收购人/被收购公司/收购方式/数量/比例 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-equity-change-report | 权益变动报告书 | 信息披露义务人/公司/变动方式/比例 | 5% 红线（待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-convertible-bond | 可转债公告 | 公司名/债券代码/转股价/赎回/回售 | 多子类（待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-corporate-bond | 公司债券公告 | 公司名/债券代码/付息/兑付/评级 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-internal-control | 内部控制审计报告 | 公司名/审计机构/缺陷/结论 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-esg-report | ESG/社会责任报告 | 公司名/环境/社会/治理数据 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-investor-activity | 投资者关系活动记录 | 公司名/活动时间/参与机构/主要内容 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-correction | 更正公告 | 公司名/原公告编号/更正内容 | |
| listed-company-supplement | 补充公告 | 公司名/原公告编号/补充内容 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-cancellation | 取消公告 | 公司名/原议程/取消原因 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-suspension | 暂停/终止上市公告 | 公司名/原因/退市整理期 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| listed-company-resumption | 股票复牌公告 | 公司名/停牌原因消除/复牌日期 | （待扩充，可走分支 B 搜索或 C 上传学习） |

## 二、国企/民企/外资/城投/互联网类

| 模板 ID | 机构 | 公告类型 | 说明 |
|---------|------|---------|------|
| soe-restructuring | 国企 | 改制公告 | 公司制改制/混合所有制 |
| soe-property-transfer | 国企 | 产权转让公告 | 国有产权交易 |
| soe-major-investment | 国企 | 重大投资公告 | |
| soe-personnel-appointment | 国企 | 人事任免公告 | |
| private-major-event | 民企 | 重大事项公告 | |
| private-personnel-change | 民企 | 人事变动公告 | |
| private-external-investment | 民企 | 对外投资公告 | |
| foreign-change-registration | 外资 | 变更登记公告 | |
| foreign-merger-division | 外资 | 合并分立公告 | |
| foreign-representative-close | 外资 | 代表处关闭公告 | |
| city-investment-bond-issuance | 城投 | 城投债发行公告 | 发行人/债券/评级/募集资金用途 |
| city-investment-bond-redemption | 城投 | 兑付公告 | |
| city-investment-rating | 城投 | 评级公告 | 主体/债项评级 |
| city-investment-trustee-report | 城投 | 受托管理事务报告 | |
| city-investment-fund-use | 城投 | 资金使用情况公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| internet-algorithm-filing | 互联网 | 算法备案公告 | |
| internet-data-security | 互联网 | 数据安全公告 | |
| internet-platform-rule-change | 互联网 | 平台规则变更公告 | |
| internet-compliance-rectification | 互联网 | 合规整改公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |

## 三、金融机构类

### 银行（bank）
| 模板 ID | 公告类型 | 说明 |
|---------|---------|------|
| bank-policy-bond | 政策性银行金融债发行公告 | 待扩充，实际由通用模板 bank-bond-issuance 覆盖；如需独立模板可走分支 B 搜索或 C 上传学习 |
| bank-state-owned-bond | 国有大行金融债/资本补充工具 | 待扩充，由 bank-bond-issuance 覆盖 |
| bank-joint-stock-bond | 股份制银行金融债 | 待扩充，由 bank-bond-issuance 覆盖 |
| bank-city-commercial-bond | 城商行金融债 | 待扩充，由 bank-bond-issuance 覆盖 |
| bank-rural-credit-bond | 农商行/农信社金融债 | 待扩充，由 bank-bond-issuance 覆盖 |
| bank-annual-report | 银行年度报告 | |
| bank-related-transaction | 银行关联交易公告 | |
| bank-executive-change | 银行高管变动公告 | |
| bank-branch-change | 银行分支机构变更公告 | |

### 券商（securities）
| 模板 ID | 公告类型 | 说明 |
|---------|---------|------|
| securities-bond-issuance | 券商金融债/次级债发行 | |
| securities-annual-report | 券商年报 | |
| securities-risk-control | 风险控制指标公告 | |
| securities-classification-rating | 分类评级结果公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |

### 基金（fund-public / fund-private）

基金类模板按公募/私募拆分为 `templates/fund-public-*.json` 与 `templates/fund-private-*.json` 两类平铺文件。

**公募基金（fund-public）**
| 模板 ID | 公告类型 | 说明 |
|---------|---------|------|
| fund-public-prospectus | 公募基金招募说明书 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-contract | 基金合同 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-sale | 份额发售公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-quarterly-report | 基金季度报告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-interim-report | 基金半年度报告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-annual-report | 基金年度报告 | |
| fund-public-nav | 净值公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-dividend | 基金分红公告 | |
| fund-public-shareholders-meeting | 持有人大会公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| fund-public-manager-change | 基金经理变更公告 | |
| fund-public-liquidation | 基金清盘公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |

**私募基金（fund-private）**
| 模板 ID | 公告类型 |
|---------|---------|
| fund-private-filing | 私募基金备案信息 |
| fund-private-change | 私募基金重大事项变更 |
| fund-private-liquidation | 私募基金清算报告 |

### 保险/信托/期货
| 模板 ID | 公告类型 |
|---------|---------|
| insurance-bond-issuance | 保险资本补充债 |
| insurance-annual-report | 保险公司年报 |
| insurance-solvency | 偿付能力公告 |
| insurance-product-discontinuance | 产品停售公告 |
| trust-establishment | 信托产品成立公告 |
| trust-liquidation | 信托清算公告 |
| futures-annual-report | 期货公司年报 |
| futures-risk-control | 期货风险监管指标 |

### 社保/主权基金
| 模板 ID | 公告类型 |
|---------|---------|
| pension-annual-report | 社保/年金年度报告 |
| sovereign-fund-annual-report | 主权基金年报 |

## 四、政府与公共机构类

### 政府（government）
| 模板 ID | 公告类型 | 说明 |
|---------|---------|------|
| government-normative-document | 规范性文件 | GB/T 9704 红头公文 |
| government-personnel-appointment | 人事任免公告 | |
| government-people-congress | 人大公告 | |
| government-work-report | 政府工作报告 | |
| government-policy-interpretation | 政策解读 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| government-procurement | 政府采购公告 | 招标/中标/更正 |
| government-land-transfer | 土地出让公告 | |
| government-investment-promotion | 招商引资公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |

### 事业单位/高校/协会/慈善
| 模板 ID | 机构 | 公告类型 |
|---------|------|---------|
| institution-recruitment | 事业单位 | 招聘公告 |
| institution-procurement | 事业单位 | 采购公告 |
| institution-restructuring | 事业单位 | 改制公告 |
| university-admission-brochure | 高校 | 招生简章 |
| university-recruitment | 高校 | 招聘公告 |
| university-admission-notice | 高校 | 录取通知（待扩充，可走分支 B 搜索或 C 上传学习） |
| university-degree-announcement | 高校 | 学位授予公告 |
| university-employment-report | 高校 | 毕业生就业质量报告 |
| university-quality-report | 高校 | 年度质量报告（待扩充，可走分支 B 搜索或 C 上传学习） |
| association-member-meeting | 协会 | 会员大会通知 |
| association-standard-release | 协会 | 行业标准发布 |
| association-self-discipline | 协会 | 自律处分公告 |
| charity-annual-report | 慈善 | 年度工作报告 |
| charity-project-establishment | 慈善 | 项目立项公告 |
| charity-fund-use | 慈善 | 资金使用公告 |
| charity-term-change | 慈善 | 换届公告 |

### 司法（judicial）
| 模板 ID | 公告类型 | 说明 |
|---------|---------|------|
| judicial-court-notice | 法院公告 | 送达/开庭/判决/执行 |
| judicial-bankruptcy | 破产公告 | 受理/债权人会议/分配 |
| judicial-auction | 拍卖公告 | 司法拍卖 |
| judicial-liquidation | 清算公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |

## 五、招投标类（bidding）

| 模板 ID | 公告类型 | 说明 |
|---------|---------|------|
| bidding-tender-notice | 招标公告 | 公开招标/邀请招标 |
| bidding-prequalification | 资格预审公告 | |
| bidding-candidate-publicity | 中标候选人公示 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| bidding-result | 中标结果公告 | |
| bidding-correction | 更正公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |
| bidding-termination | 终止公告 | （待扩充，可走分支 B 搜索或 C 上传学习） |

## 六、其他

| 模板 ID | 机构 | 公告类型 |
|---------|------|---------|
| overseas-listed-annual-report | 海外上市 | 年报（20-F/年报） |
| overseas-listed-insider-info | 海外上市 | 内幕消息公告 |
| overseas-listed-voluntary | 海外上市 | 自愿性公告 |
| reits-prospectus | 公募REITs | 招募说明书 |
| reits-listing | 公募REITs | 上市公告书 |
| reits-periodic-report | 公募REITs | 定期报告 |
| reits-distribution | 公募REITs | 收益分配公告 |
| professional-change | 专业机构 | 机构变更公告 |
| professional-partner-change | 专业机构 | 合伙人变动公告 |

## 公告类型选择指引

用户描述模糊时按关键词匹配：
- "年报/annual report" -> annual-report 系列
- "业绩预告/快报" -> performance-forecast / performance-express
- "董事会决议/监事会决议" -> board-resolution / supervisor-resolution
- "股东大会" -> shareholders-meeting-notice / -resolution
- "分红/派息/送股" -> dividend
- "重组/并购" -> major-asset-restructuring
- "关联交易" -> related-party-transaction
- "担保" -> external-guarantee
- "增减持" -> shareholding-change
- "股权激励" -> equity-incentive
- "招股/IPO" -> prospectus
- "可转债" -> convertible-bond
- "城投债" -> city-investment-bond-issuance
- "金融债" -> bank-*-bond / securities-bond-issuance
- "基金分红/清盘/经理变更" -> fund-public-dividend / -liquidation / -manager-change
- "红头文件/规范性文件" -> government-normative-document
- "人事任免" -> government-personnel-appointment / soe-personnel-appointment
- "招生简章" -> university-admission-brochure
- "招标/中标" -> bidding-tender-notice / -result
- "法院/破产/拍卖" -> judicial-*

## 模板缺失处理

若用户要的公告类型在 `templates/` 下找不到对应 JSON：
1. 在本表中查找模板 ID，确认是否已规划但未实现。当前手工模板 93 个（可用 `python tests/validate_templates.py` 统计核对），其余标注"待扩充"的按需迭代
2. 引导用户走分支 B（搜索扩充库）：从 cninfo/官网搜索同类公告，解析后入库
3. 或走分支 C（上传解析）：用户提供样本公告（PDF/图片/链接），解析后入库
4. 入库后即可在分支 A 中使用


> 本文合并了同主题的旧文档，相关分节见下方。

---

## 机构分类全表

本 skill 覆盖 25 类机构，模板统一平铺在 `templates/<机构类型>-<公告类型>.json`（文件名前缀即机构类型）。机构类型决定公告的语体、字体规范、必备字段。

### 一、企业类

#### 1. listed-company（上市公司）
- **范围**：沪深北交所上市公司（A/B 股）、海外上市公司（H 股/ADR，见 overseas-listed）
- **典型公告**：年报/季报/半年报、业绩预告/快报、董事会决议、股东大会通知、分红派息、重大资产重组、关联交易、增减持、股权激励、招股说明书、上市公告书、收购报告书、权益变动报告书、可转债公告、公司债公告
- **监管依据**：证监会《上市公司信息披露管理办法》、沪深北交所上市规则
- **字体规范**：宋体正文 + 黑体标题（见 `listed-disclosure` 预设）
- **必备字段**：公司全称、证券代码、交易所、公告编号、报告期、发布日期

#### 2. soe（国有企业）
- **范围**：中央企业（央企）、地方国企、国有控股上市公司（上市公司公告走 listed-company）
- **典型公告**：改制公告、产权转让、重大投资、人事任免、年度履职报告
- **监管依据**：国资委《企业国有资产法》《企业国有资产监督管理条例》
- **字体规范**：政务风格（仿宋正文 + 黑体标题，部分用红头）
- **必备字段**：企业全称、统一社会信用代码、所属国资委层级

#### 3. private（民营企业）
- **范围**：非上市民营企业、民营控股集团
- **典型公告**：重大事项、人事变动、对外投资、担保公告
- **字体规范**：商业简洁风格（见 `commercial-clean` 预设）

#### 4. foreign（外资机构）
- **范围**：外商投资企业、外资金融机构在华子公司、代表处
- **典型公告**：变更登记、合并分立、代表处关闭、合规公告
- **监管依据**：《外商投资法》及实施条例
- **字体规范**：中英双语，正文中文宋体+英文 Times New Roman

#### 5. city-investment（地方城投平台）
- **范围**：地方政府融资平台（城投公司、交投公司、建投公司等）
- **典型公告**：城投债发行、兑付公告、评级报告、受托管理事务报告、资金使用情况、重大资产重组
- **监管依据**：交易商协会《非金融企业债务融资工具管理办法》、发改委企业债规则
- **字体规范**：上市公司规范披露风格
- **必备字段**：发行人全称、债券简称、债券代码、信用评级机构

#### 6. internet（互联网大厂）
- **范围**：大型互联网平台公司（已上市走 listed-company）
- **典型公告**：算法备案、数据安全公告、平台规则变更、合规整改、用户协议更新
- **监管依据**：《网络安全法》《数据安全法》《个人信息保护法》《互联网信息服务算法推荐管理规定》
- **字体规范**：商业简洁风格

### 二、金融机构类

#### 7. bank（银行）
按子类细分，模板目录 `bank/` 下用前缀区分：
- **bank-policy**（政策性银行）：国家开发银行、中国进出口银行、中国农业发展银行。发金融债、政策性贷款公告
- **bank-state-owned**（国有大行）：工行、农行、中行、建行、交行、邮储。上市公告走 listed-company，金融债走银行间
- **bank-joint-stock**（股份制银行）：招行、浦发、中信、兴业、民生、光大、华夏、平安、广发等
- **bank-city-commercial**（地方城商行）：北京银行、上海银行、江苏银行等
- **bank-rural-credit**（农村信用社/农商行）：省联社、农商行、村镇银行
- **典型公告**：金融债发行/兑付、资本补充工具（永续债/二级资本债）、年度报告、关联交易、高管变动、分支机构变更
- **监管依据**：银保监会《商业银行信息披露办法》、人行《全国银行间债券市场金融债券发行管理办法》

#### 8. securities（券商）
- **范围**：证券公司、证券金融公司
- **典型公告**：金融债发行、次级债发行、年报、风险控制指标公告、重大关联交易、分类评级结果
- **监管依据**：证监会《证券公司监督管理条例》《证券公司信息披露管理办法》

#### 9. fund-public（公募基金）
- **范围**：公募基金管理公司
- **典型公告**：基金招募说明书、基金合同、份额发售公告、定期报告（季/中/年报）、净值公告、分红公告、持有人大会、基金经理变更、基金清盘、重大事项
- **监管依据**：证监会《公开募集证券投资基金信息披露管理办法》
- **必备字段**：基金全称、基金简称、基金代码、基金管理人、基金托管人

#### 10. fund-private（私募基金）
- **范围**：私募证券投资基金、私募股权投资基金、创业投资基金管理人
- **典型公告**：基金备案信息、重大事项变更、清算报告、投资人通知
- **监管依据**：中基协《私募投资基金信息披露管理办法》

#### 11. insurance（保险公司）
- **范围**：人身险、财险、再保险、保险资管
- **典型公告**：资本补充债发行、年报、偿付能力公告、重大关联交易、产品停售
- **监管依据**：银保监会《保险公司信息披露管理办法》

#### 12. trust（信托公司）
- **典型公告**：信托产品成立/清算、年报、重大风险事件
- **监管依据**：银保监会《信托公司管理办法》

#### 13. futures（期货公司）
- **典型公告**：年报、风险监管指标、重大事项
- **监管依据**：证监会《期货公司监督管理办法》

#### 14. pension（社保/养老基金）
- **范围**：全国社保基金、基本养老保险基金、企业年金、职业年金
- **典型公告**：年度报告、投资收益公告、管理人变更

#### 15. sovereign-fund（主权财富基金）
- **范围**：中投公司、外汇储备投资
- **典型公告**：年报、合规声明

### 三、政府与公共机构类

#### 16. government（政府机构）
- **范围**：国务院各部委、省级/地市级/县区级政府
- **典型公告**：规范性文件、人事任免、人大公告、政府工作报告、政府采购公告、土地出让公告、招商引资公告、政策解读
- **监管依据**：《政府信息公开条例》、GB/T 9704-2012《党政机关公文格式》
- **字体规范**：政务红头公文风格（见 `government-redhead` 预设）
- **必备字段**：发文机关、发文字号、签发人、成文日期、印发日期

#### 17. institution（事业单位）
- **范围**：科研院所、公立医院、公立学校（高校见 university）、媒体单位、图书馆/博物馆
- **典型公告**：招聘公告、采购公告、改制公告、重大事项
- **字体规范**：政务风格

#### 18. university（高校）
- **范围**：普通高校、职业院校、独立学院
- **典型公告**：招生简章、招聘公告、录取通知、学位授予公告、毕业生就业质量报告、年度质量报告、重大事项
- **监管依据**：教育部《普通高等学校招生工作规定》《高等学校信息公开办法》

#### 19. association（行业协会/商会）
- **范围**：全国性行业协会、地方协会、商会、联合会
- **典型公告**：会员大会通知、行业标准发布、自律处分、会费调整
- **监管依据**：《社会团体登记管理条例》

#### 20. charity（慈善基金会/社会组织）
- **范围**：基金会、社会服务机构、民办非企业单位
- **典型公告**：年度工作报告、项目立项、资金使用、换届公告
- **监管依据**：《慈善法》《基金会管理条例》

#### 21. professional（专业服务机构）
- **范围**：律师事务所、会计师事务所、税务师事务所、咨询公司、评估机构
- **典型公告**：机构变更、合伙人变动、专业意见声明
- **字体规范**：商业简洁风格

### 四、其他类

#### 22. overseas-listed（海外上市公司）
- **范围**：港股、美股（ADR）、伦交所、新交所等中概股
- **典型公告**：年报（20-F/年报）、公告与通告、自愿性公告、内幕消息公告
- **监管依据**：港交所上市规则、SEC 规则、SOX 法案
- **字体规范**：中英双语，繁简体区分

#### 23. reits（公募 REITs）
- **范围**：基础设施公募 REITs
- **典型公告**：招募说明书、上市公告书、定期报告、份额发售、收益分配、重大事项
- **监管依据**：证监会《公开募集基础设施证券投资基金指引》

#### 24. judicial（司法机构）
- **范围**：法院、检察院、破产管理人
- **典型公告**：法院公告（送达/开庭/判决/执行）、破产公告、拍卖公告、清算公告
- **监管依据**：《民事诉讼法》《企业破产法》及相关司法解释
- **字体规范**：政务风格

#### 25. bidding（招投标）
- **范围**：招标人、招标代理机构、投标人、中标人
- **典型公告**：招标公告、资格预审公告、中标候选人公示、中标结果公告、更正公告、终止公告
- **监管依据**：《招标投标法》《政府采购法》及实施条例
- **必备字段**：项目名称、项目编号、招标人、招标代理、开标时间、评标结果

### 机构类型选择指引

用户描述模糊时按以下规则匹配：
- 提到"上市/股票代码/A股/H股" -> listed-company 或 overseas-listed
- 提到"城投/融资平台/城投债" -> city-investment
- 提到"银行/政策性/国有大行/股份制/城商行/农商行" -> bank（按子类）
- 提到"公募基金/私募基金/基金经理" -> fund-public 或 fund-private
- 提到"政府/部委/省政府/市政府/红头文件" -> government
- 提到"高校/大学/招生" -> university
- 提到"法院/破产/拍卖" -> judicial
- 提到"招标/投标/中标/政府采购" -> bidding
- 提到"央企/国企" -> soe
- 提到"保险公司/信托/期货" -> insurance/trust/futures
