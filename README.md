# ⚙️ 机械设计 AI 助手

> 面向机械专业学生的在线设计计算工具：免费计算器 + 课程设计向导 + 会调用计算工具的 AI 问答，结果可一键导出 Word 计算书。

**在线体验：** https://mech-design-ai-gg6hkpcq4pkbkh2qxv84rs.streamlit.app/ （访问密码向作者获取）

---

## ✨ 功能特性

### 1. 免费计算器（不用 Key，打开就能算）
- **齿轮几何参数**：分度圆、齿顶圆、齿根圆、齿距
- **扭矩**：T = 9550000·P/n（N·mm / N·m）
- **轴的最小直径估算**：45钢 / 40Cr / Q235
- **平键选择与强度校核**：GB/T 1096 A 型平键，查表选 b×h、选键长，校核挤压与剪切
- **轴承寿命**：L10、L10h（球轴承 / 滚子轴承）

### 2. 课程设计向导（不用 Key，一键跑完整套）
输入功率、转速、总传动比，自动完成整条设计链：
- **单级圆柱齿轮减速器**：传动比分配 → 齿轮强度设计 → 轴径估算 → 平键校核 → 轴承寿命
- **两级展开式减速器 + V带传动**：V带传动比分配 → 三级轴转速/功率/扭矩 → 两级齿轮强度设计 → 三根轴的轴径、平键、轴承校核

输出 **7 个（单级）/ 11 个（两级）** 结果表，自动记入侧边栏「计算书」。

### 3. AI 问答（使用访客自己的 DeepSeek API Key）
- 自然语言提问，例如：“轴径 20mm，扭矩 40 N·m，选什么平键？”
- AI **必须调用内置计算工具**（不口算），再汇总成中文回答
- 支持多轮对话，例如接着问“上面那个工况的轴承寿命呢？”
- 支持整套课程设计：“帮我用两级带传动做课程设计，P=4，n=960，i=3”

### 4. 计算书与 Word 导出
- 免费计算器算一次、AI 调用一次工具，都会记入侧边栏「计算书」
- 支持一键导出 `.docx`（包含输入参数 + 结果表格，可直接放进课程设计报告）

### 5. 访问密码（可选）
- 在 Streamlit Cloud 的 Secrets 里配置 `APP_PASSWORD` 即启用；不配置则不启用

---

## 🖼️ 界面预览

**免费计算器**
![免费计算器](screenshots/01-免费计算器.png)

**课程设计向导（两级展开式 + V带传动）**
![课程设计向导](screenshots/02-课程设计向导.png)

**AI 问答（填入自己的 Key 后可用）**
![AI 问答](screenshots/03-AI问答.png)

---

## 🚀 快速上手

1. 打开在线链接，输入访问密码
2. 不用 AI 也能直接算：切到「🧮 免费计算器」或「🧭 课程设计向导」
3. 想用 AI：先在左侧输入自己的 DeepSeek API Key（`sk-` 开头，去 platform.deepseek.com 创建），再切到「💬 AI 问答」

详细使用步骤和常见问题见 [`使用说明.md`](使用说明.md)。

---

## 🧠 计算依据与简化假定

| 项目 | 依据 / 公式 |
|---|---|
| 齿轮几何 | 标准直齿圆柱齿轮：d = m·z，da = m·(z+2)，df = m·(z−2.5)，p = π·m |
| 扭矩 | T = 9550000·P/n（N·mm） |
| 轴径估算 | d ≥ A0·(P/n)^(1/3)，A0：45钢 110，40Cr 100，Q235 118（扭转强度初估） |
| 平键 | GB/T 1096 A 型平键；挤压 σp = 4T/(d·h·l) ≤ 100 MPa，剪切 τ = 2T/(d·b·l) ≤ 60 MPa，工作长度 l = L−b |
| 轴承寿命 | L10 = (C/P)^p（百万转），L10h = 10^6·L10/(60·n)；球轴承 p=3，滚子轴承 p=10/3 |
| 齿轮强度设计（向导） | 齿面接触 + 齿根弯曲简化校核，在标准模数表中选最小可用模数 |
| 向导简化假定 | φa = 0.8，K = 1.3，ZH = 2.5，ZE = 189.8，YFa·YSa = 4.2；效率：单级 0.97；两级方案按带 0.96 / 每级齿轮 0.97 / 每对轴承 0.99；轴承当量动载荷 ≈ 1.5×径向力；许用应力取材料常用值 |

> ⚠️ **免责声明**：本工具结果仅用于课程设计初稿与学习参考，最终结果请以教材、课程设计规范及指导老师要求为准。未包含轴弯扭合成校核、箱体结构、密封润滑等内容。

---

## 🛠️ 技术栈

- **语言**：Python 3
- **界面**：Streamlit（单文件应用，`app.py`）
- **AI**：OpenAI SDK（`base_url="https://api.deepseek.com"`，模型 `deepseek-chat`），Function Calling 工具调用 + 多轮循环
- **文档导出**：python-docx

**代码结构（`app.py`，约 800 行）**
- 访问密码门 → 计算书工具函数 → 5 个基础计算函数（`chi_lun` / `niu_ju` / `zhou_jing` / `ping_jian` / `zhoucheng_shouming`）→ 工具 JSON 定义与 `FUNCS` 分发表 → `SYSTEM` 提示词 → `ask_ai` 工具调用循环 → `build_docx_bytes` → 课程设计向导（`gear_design` / `run_wizard` / `run_wizard_two_stage` / `course_design`）→ 侧边栏 Key 与计算书 → 三个标签页

---

## 💻 本地运行

```bash
pip install -r requirements.txt
python -m streamlit run app.py
```

浏览器会自动打开 `http://localhost:8501`。免费计算器和课程设计向导不需要 API Key；AI 问答需要 DeepSeek API Key。

---

## ☁️ 部署到 Streamlit Community Cloud

1. 在 GitHub 新建公开仓库，上传 `app.py`、`requirements.txt`（以及 `README.md`、`screenshots/`）
2. 打开 share.streamlit.io → Create app → 选择仓库、分支 `main`、入口文件 `app.py` → Deploy
3. 部署完成后，在应用 **Settings → Secrets**（TOML 格式）中配置：

```toml
APP_PASSWORD = "你设置的访问密码"
```

   `APP_PASSWORD` 可选，不填则不启用密码门。
   当前版本的 AI 问答使用**访客自己的 Key**，因此 Secrets 中不需要配置 `DEEPSEEK_API_KEY`。
4. 修改 GitHub 上的 `app.py` 后，Streamlit Cloud 通常会自动重新构建；若没生效，点应用右下角 Manage app → ⋮ → Reboot app

---

## 🔐 隐私与安全

- 访客的 DeepSeek API Key 只保存在当前会话的服务器内存中（`st.session_state`）：不写入文件、不进代码仓库、不显示给其他人；刷新或关闭页面后需重新填写
- `APP_PASSWORD` 只保存在 Streamlit Cloud 的 Secrets 中，不写进 GitHub 代码
- 代码仓库中不含任何 API Key（`.gitignore` 已排除 `.streamlit/secrets.toml`）
- 如果 API Key 曾出现在聊天记录/截图里，请到 platform.deepseek.com 作废并重新创建

---

## 📌 已知限制与后续计划

- [ ] 轴弯扭合成强度校核、安全系数计算
- [ ] 齿轮强度迭代优化、多种齿轮材料/热处理
- [ ] 方案对比表（单级 vs 两级）
- [ ] 更多轴承型号数据库、键槽增大系数细化
- [ ] 计算书支持插入学生信息与课程设计封面

---

## 👤 作者

机械专业大二学生 · 用 AI 编程完成的第一个完整项目（2026 年 12 月）
