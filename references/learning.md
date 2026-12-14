# 学习进化机制

公告 skill 的自主学习进化功能。skill 从使用过程中学习，自动优化模板、字段、预设，逐步适应用户习惯。

## 一、4 大学习功能

### 1. 使用习惯记录 + 偏好画像

**触发**：每次分支 A 生成公告后自动记录。

**记录内容**：
- 时间戳、模板 ID、机构类型、公告类型
- 字段值（脱敏后的默认值，如公司名、日期格式）
- 使用的风格预设
- 字体覆盖配置（如果用户自定义了字体）
- 修改记录（哪些字段/文字被用户改过）

**存储**：`library/learning_log.json`（JSON 数组，每条一条记录）

**分析**：`learning_engine.py analyze` 统计生成偏好画像 `user_preferences.json`：
- 最常用模板排行
- 最常用预设
- 字段默认值（出现 ≥2 次的值自动记录）
- 字体偏好（用户频繁覆盖的字体配置）
- 频繁修改字段（被改 ≥3 次的字段标记为优化候选）

### 2. 从上传公告学习新模板

**触发**：分支 C 解析公告后，用户确认入库时。

**流程**：
1. `learning_engine.py learn-template --parsed <result.json>` 读取解析结果
2. 从 Markdown 正文提取章节结构（标题/正文/子章节）
3. 从表格提取字段（列名 -> 字段 key/label）
4. 推断机构类型（从标题/内容/证券代码关键词）
5. 推荐风格预设（按机构类型映射）
6. 生成模板候选 JSON，存入 `template_suggestions.json`（status=pending）
7. 用户确认后 `learning_engine.py apply --id <suggestion_id>` 入库

**置信度**：
- 有章节 + 有字段：0.6（中等可信）
- 仅有章节或字段：0.3（低可信，需人工校验）

### 3. 模板优化建议

**触发**：`learning_engine.py suggest`（在偏好画像生成后运行）。

**逻辑**：
- 扫描偏好画像中的 `frequent_modifications`
- 某字段被修改 ≥3 次 -> 生成优化建议
- 建议内容："字段 X 被用户修改 N 次，建议检查模板默认值或字段定义"

**存储**：`template_suggestions.json`（type=optimization, status=pending）

**应用**：用户查看建议后手动调整模板（优化建议不自动改模板，仅提示）

### 4. 个性化风格预设

**触发**：`learning_engine.py suggest`（同上）。

**逻辑**：
- 扫描偏好画像中的 `font_overrides`
- 若用户有 ≥2 项字体覆盖（如总是把标题改微软雅黑、正文改宋体）
- 加载最常用预设作为基础
- 合并用户字体偏好，生成 `user-personalized` 预设
- 存入 `library/user_presets/user-personalized.json`

**使用**：生成公告时可选 `--preset user-personalized`（个性化预设自动出现在可选列表中）

## 二、触发时机

| 场景 | 自动/手动 | 动作 |
|------|----------|------|
| 分支 A 生成公告后 | 自动 | `learning_engine.py log` 记录使用 |
| 分支 A 用户修改字体后 | 自动 | 记录 font_overrides |
| 分支 C 解析公告后 | 半自动 | 提示"是否从该公告学习模板？"，用户确认后 `learn-template` |
| 分支 D 管理库时 | 手动 | `learning_engine.py analyze` + `suggest` |
| 查看建议 | 手动 | `learning_engine.py suggestions` |
| 应用建议 | 手动 | `learning_engine.py apply --id <id>` |

## 三、数据存储

| 文件 | 说明 |
|------|------|
| `library/learning_log.json` | 使用日志（数组，每条一条记录） |
| `library/user_preferences.json` | 偏好画像（analyze 后生成） |
| `library/template_suggestions.json` | 模板/优化/预设建议列表 |
| `library/user_presets/` | 个性化风格预设目录 |
| `library/templates.db` | 本地运行时动态创建的 SQLite 索引，不随 Skill 打包（learned 模板入库后更新） |

## 四、命令行接口

```bash
# 记录一次使用
python scripts/learning_engine.py log --template <id> --preset <preset> --fields <data.json> [--modified <mods.json>] [--font-overrides <fonts.json>]

# 分析日志，生成偏好画像
python scripts/learning_engine.py analyze

# 从解析后的公告学习新模板
python scripts/learning_engine.py learn-template --parsed <result.json> [--institution <type>]

# 生成优化建议 + 个性化预设
python scripts/learning_engine.py suggest

# 查看所有建议
python scripts/learning_engine.py suggestions [--type optimization|template|preset] [--status pending|applied|rejected]

# 应用某条建议
python scripts/learning_engine.py apply --id <suggestion_id>
```

## 五、进化循环

```
用户生成公告 -> log 记录 -> accumulate 日志
                                    |
                          analyze 偏好画像
                                    |
                          suggest 生成建议
                           /        |        \
                  优化建议    模板建议    个性化预设
                      |          |          |
                   人工审核   apply 入库   自动生成
                      |          |          |
              模板字段优化   新模板可用   user-personalized 预设
                      \          |          /
                       \         |         /
                        下次生成时自动应用
```

## 六、隐私与安全

- 使用日志仅存本地（`library/learning_log.json`），不上传任何外部服务
- 字段值脱敏：仅记录字段 key 和值类型，敏感数据（如金额、身份证号）不记录具体值
- GPT-4o vision 兜底 OCR 时仅发图片，不发使用日志
- 用户可随时清除学习数据：删除 `library/learning_log.json` 和 `user_preferences.json`

## 七、与分支 A/B/C/D 的集成

- **分支 A**（生成公告）：生成后自动 `log`；预览修改后导出时记录修改内容
- **分支 B**（搜索扩充）：搜索到公告后走分支 C 解析，再走 `learn-template`
- **分支 C**（上传解析）：解析后提示"是否学习该公告的模板结构？"
- **分支 D**（管理库）：增加"查看学习建议"子功能，可浏览/应用/拒绝建议
