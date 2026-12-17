import io
import json
import math
from datetime import datetime

import streamlit as st
from openai import OpenAI

st.set_page_config(page_title="机械设计 AI 助手", page_icon="⚙️", layout="centered")

if "calc_records" not in st.session_state:
    st.session_state.calc_records = []


def add_record(title, params, result):
    """把一次计算记入『计算书』，供导出 Word 用。"""
    st.session_state.calc_records.append(
        {"title": title, "params": dict(params), "result": dict(result)}
    )


def show_result(result):
    st.table([{"项目": k, "结果": str(v)} for k, v in result.items()])


# ---------- 工具1：齿轮几何参数 ----------
def chi_lun(m, z):
    return {
        "分度圆直径d_mm": round(m * z, 3),
        "齿顶圆直径da_mm": round(m * (z + 2), 3),
        "齿根圆直径df_mm": round(m * (z - 2.5), 3),
        "齿距p_mm": round(math.pi * m, 3),
    }


# ---------- 工具2：扭矩 ----------
def niu_ju(P, n):
    T = 9550000 * P / n
    return {"扭矩T_Nmm": round(T, 1), "扭矩T_Nm": round(T / 1000, 2)}


# ---------- 工具3：轴的最小直径估算 ----------
A0_TABLE = {"45钢": 110, "40Cr": 100, "Q235": 118}


def zhou_jing(P, n, cailiao):
    A0 = A0_TABLE[cailiao]
    d = A0 * (P / n) ** (1 / 3)
    return {"材料": cailiao, "A0": A0, "估算最小轴径d_mm": round(d, 2)}


# ---------- 工具4：平键选择与校核 ----------
# (轴径上限mm, 键宽b, 键高h)  依据 GB/T 1096
PINGJIAN_TABLE = [
    (8, 2, 2), (10, 3, 3), (12, 4, 4), (17, 5, 5),
    (22, 6, 6), (30, 8, 7), (38, 10, 8), (44, 12, 8),
    (50, 14, 9), (58, 16, 10), (65, 18, 11), (75, 20, 12),
    (85, 22, 14), (95, 25, 14), (110, 28, 16), (130, 32, 18),
    (150, 36, 20), (170, 40, 22), (200, 45, 25),
]
KEY_LENGTHS = [6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40,
               45, 50, 56, 63, 70, 80, 90, 100, 110, 125, 140, 160, 180, 200]


def ping_jian(d, T):
    """d: 轴径 mm；T: 扭矩 N·mm。返回推荐平键规格与强度校核。"""
    b, h = PINGJIAN_TABLE[-1][1], PINGJIAN_TABLE[-1][2]
    for dmax, bb, hh in PINGJIAN_TABLE:
        if d <= dmax:
            b, h = bb, hh
            break

    sigma_p_allow = 100   # 静载钢制轮毂，许用挤压应力 MPa
    tau_allow = 60        # 许用剪切应力 MPa

    l_need = 4 * T / (d * h * sigma_p_allow)          # 需要的工作长度
    L = KEY_LENGTHS[-1]
    for cand in KEY_LENGTHS:
        if cand >= l_need + b:                         # A型平键工作长度 = L - b
            L = cand
            break

    l_work = L - b
    sigma_p = 4 * T / (d * h * l_work)
    tau = 2 * T / (d * b * l_work)

    return {
        "轴径d_mm": d,
        "键截面b×h_mm": f"{b}×{h}",
        "推荐键长L_mm": L,
        "工作长度l_mm": l_work,
        "挤压应力MPa": round(sigma_p, 2),
        "剪切应力MPa": round(tau, 2),
        "许用挤压应力MPa": sigma_p_allow,
        "许用剪应力MPa": tau_allow,
        "结论": "挤压与剪切均满足（静载）"
               if sigma_p <= sigma_p_allow and tau <= tau_allow
               else "不满足，需加长键或增大轴径",
        "注意": "键长不应超过轮毂长度；A型平键工作长度按 L-b 计。",
    }


# ---------- 工具5：轴承寿命 ----------
def zhoucheng_shouming(C, P, n, leixing="球轴承"):
    """C、P 单位 kN，n 单位 r/min。返回 L10（百万转）与 L10h（小时）。"""
    p = 3 if leixing == "球轴承" else 10 / 3
    L10 = (C / P) ** p
    L10h = L10 * 1_000_000 / (60 * n)
    return {
        "轴承类型": leixing,
        "寿命指数p": round(p, 3),
        "L10_百万转": round(L10, 2),
        "L10h_小时": round(L10h, 1),
    }


FUNCS = {
    "chi_lun": chi_lun,
    "niu_ju": niu_ju,
    "zhou_jing": zhou_jing,
    "ping_jian": ping_jian,
    "zhoucheng_shouming": zhoucheng_shouming,
}

tools = [
    {
        "type": "function",
        "function": {
            "name": "chi_lun",
            "description": "计算标准直齿圆柱齿轮的几何参数：分度圆、齿顶圆、齿根圆直径与齿距。",
            "parameters": {
                "type": "object",
                "properties": {
                    "m": {"type": "number", "description": "模数，单位 mm"},
                    "z": {"type": "integer", "description": "齿数"},
                },
                "required": ["m", "z"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "niu_ju",
            "description": "计算扭矩 T = 9550000 × P / n，P 单位 kW，n 单位 r/min。",
            "parameters": {
                "type": "object",
                "properties": {
                    "P": {"type": "number", "description": "功率，kW"},
                    "n": {"type": "number", "description": "转速，r/min"},
                },
                "required": ["P", "n"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "zhou_jing",
            "description": "按扭转强度估算轴的最小直径 d = A0 × (P/n)^(1/3)，仅供参考初估。",
            "parameters": {
                "type": "object",
                "properties": {
                    "P": {"type": "number", "description": "功率，kW"},
                    "n": {"type": "number", "description": "转速，r/min"},
                    "cailiao": {"type": "string", "description": "轴材料", "enum": ["45钢", "40Cr", "Q235"]},
                },
                "required": ["P", "n", "cailiao"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ping_jian",
            "description": "按轴径选择普通平键（GB/T 1096 A型）并校核挤压与剪切强度。d 单位 mm，T 单位 N·mm（用户若给 N·m 需乘以1000）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "d": {"type": "number", "description": "轴径，单位 mm"},
                    "T": {"type": "number", "description": "扭矩，单位 N·mm"},
                },
                "required": ["d", "T"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "zhoucheng_shouming",
            "description": "计算滚动轴承基本额定寿命 L10=(C/P)^p（百万转）及小时寿命 L10h=10^6/(60n)×(C/P)^p。球轴承 p=3，滚子轴承 p=10/3。C、P 单位 kN，n 单位 r/min。",
            "parameters": {
                "type": "object",
                "properties": {
                    "C": {"type": "number", "description": "基本额定动载荷，kN"},
                    "P": {"type": "number", "description": "当量动载荷，kN"},
                    "n": {"type": "number", "description": "转速，r/min"},
                    "leixing": {"type": "string", "description": "轴承类型", "enum": ["球轴承", "滚子轴承"]},
                },
                "required": ["C", "P", "n"],
            },
        },
    },
]

SYSTEM = (
    "你是一位资深机械设计工程师。凡是涉及齿轮几何参数、扭矩、轴径、平键、轴承寿命的计算，"
    "必须调用对应工具，不允许自己口算。工具已内置常用工程假设（如材料 A0 值、静载许用应力），"
    "只要用户给出工具所需的基本参数就直接调用，不要先追问材料或工况。信息实在不足时再向用户确认。"
    "回答简洁，用中文，并提醒估算结果的适用范围。"
)


def ask_ai(messages, api_key):
    """用访问者自己的 api_key 调 DeepSeek；Key 只存在于本次会话内存。"""
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")
    calls = []
    while True:
        try:
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=messages,
                tools=tools,
                timeout=30,
            )
        except Exception as e:
            text = str(e)
            low = text.lower()
            if "401" in text or "authentication" in low or "invalid api key" in low or "incorrect api key" in low:
                raise RuntimeError("你的 API Key 无效或已作废，请更换后重试。")
            if "402" in text or "insufficient balance" in low:
                raise RuntimeError("你的 DeepSeek 账户余额不足，请充值后重试。")
            raise RuntimeError(f"调用 AI 失败：{text}")

        msg = response.choices[0].message
        if msg.tool_calls:
            messages.append(msg.model_dump())
            for call in msg.tool_calls:
                args = json.loads(call.function.arguments)
                name = call.function.name
                calls.append((name, args))
                result = FUNCS[name](**args)
                add_record(f"AI 调用：{name}", args, result)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                })
            continue
        messages.append({"role": "assistant", "content": msg.content})
        return msg.content, calls


def build_docx_bytes():
    """把计算书拼成 Word 文档，返回字节流。"""
    from docx import Document

    doc = Document()
    doc.add_heading("机械设计计算书", 0)
    doc.add_paragraph(f"生成时间：{datetime.now():%Y-%m-%d %H:%M}")

    records = st.session_state.get("calc_records", [])
    if not records:
        doc.add_paragraph("（暂无计算记录）")
    for i, rec in enumerate(records, 1):
        doc.add_heading(f"{i}. {rec['title']}", level=1)
        doc.add_paragraph("输入参数：")
        for k, v in rec["params"].items():
            doc.add_paragraph(f"{k}：{v}", style="List Bullet")
        doc.add_paragraph("计算结果：")
        table = doc.add_table(rows=1, cols=2)
        table.style = "Table Grid"
        table.rows[0].cells[0].text = "项目"
        table.rows[0].cells[1].text = "结果"
        for k, v in rec["result"].items():
            row = table.add_row().cells
            row[0].text = str(k)
            row[1].text = str(v)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ================= 访问者自己的 API Key（服务器不保存任何人的 Key） =================
if "api_key" not in st.session_state:
    st.session_state.api_key = None

with st.sidebar:
    st.header("🔑 使用你自己的 API Key")
    st.caption(
        "Key 只保存在本次会话（服务器内存）里：不写入文件、不进代码仓库、"
        "不显示给其他人。刷新或关闭页面后需要重新填写。免费计算器不用 Key。"
    )
    if not st.session_state.api_key:
        key_input = st.text_input(
            "DeepSeek API Key",
            type="password",
            placeholder="sk-...",
            help="到 platform.deepseek.com 注册并创建 API Key。",
        )
        if st.button("验证并开始"):
            k = (key_input or "").strip()
            if not k.startswith("sk-"):
                st.error("Key 格式不对：应以 sk- 开头。")
            else:
                try:
                    test_client = OpenAI(api_key=k, base_url="https://api.deepseek.com")
                    test_client.chat.completions.create(
                        model="deepseek-chat",
                        messages=[{"role": "user", "content": "hi"}],
                        max_tokens=1,
                        timeout=15,
                    )
                    st.session_state.api_key = k
                    st.rerun()
                except Exception as e:
                    st.error(f"Key 验证失败：{e}")
        st.divider()
        st.caption(
            "还没有 Key？到 **platform.deepseek.com** 注册并充值，"
            "然后创建 API Key，费用从你自己的账户按量扣。"
        )
    else:
        k = st.session_state.api_key
        st.success(f"已使用你的 Key：{k[:6]}••••{k[-4:]}")
        if st.button("退出 / 更换 Key"):
            st.session_state.api_key = None
            st.session_state.pop("messages", None)
            st.rerun()

    st.divider()
    st.subheader(f"📝 计算书（{len(st.session_state.calc_records)} 条）")
    st.caption("免费计算器算一次、AI 问答里调一次工具，都会自动记录到这里，可导出 Word。")
    if st.session_state.calc_records:
        try:
            st.download_button(
                "⬇️ 导出 Word 计算书 (.docx)",
                data=build_docx_bytes(),
                file_name="机械设计计算书.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                use_container_width=True,
            )
        except ImportError:
            st.error("导出 Word 需要先安装 python-docx：pip install python-docx，并把 python-docx 加进 requirements.txt。")
        if st.button("🗑️ 清空计算书"):
            st.session_state.calc_records = []
            st.rerun()
    else:
        st.caption("还没有记录。")

st.title("⚙️ 机械设计 AI 助手")
st.caption("齿轮 · 扭矩 · 轴径 · 平键 · 轴承寿命 ｜ 免费计算器不用 Key，AI 问答用你自己的 Key")

tab_calc, tab_ai = st.tabs(["🧮 免费计算器（不用 Key）", "💬 AI 问答（填自己的 Key）"])

with tab_calc:
    st.caption("直接填参数算，结果会自动记入左侧『计算书』。")
    tool = st.radio(
        "选择计算工具",
        ["齿轮参数", "扭矩", "轴径估算", "平键", "轴承寿命"],
        horizontal=True,
        label_visibility="collapsed",
    )

    if tool == "齿轮参数":
        c1, c2 = st.columns(2)
        m = c1.number_input("模数 m（mm）", min_value=0.1, value=2.0, step=0.1, key="g_m")
        z = c2.number_input("齿数 z", min_value=4, value=20, step=1, key="g_z")
        if st.button("计算齿轮参数", key="btn_gear"):
            r = chi_lun(m, int(z))
            add_record("齿轮几何参数", {"模数 m (mm)": m, "齿数 z": int(z)}, r)
            st.session_state.res_gear = r
        if "res_gear" in st.session_state:
            show_result(st.session_state.res_gear)

    elif tool == "扭矩":
        c1, c2 = st.columns(2)
        P = c1.number_input("功率 P（kW）", min_value=0.01, value=4.0, step=0.1, key="t_p")
        n = c2.number_input("转速 n（r/min）", min_value=1.0, value=960.0, step=10.0, key="t_n")
        if st.button("计算扭矩", key="btn_torque"):
            r = niu_ju(P, n)
            add_record("扭矩计算", {"功率 P (kW)": P, "转速 n (r/min)": n}, r)
            st.session_state.res_torque = r
        if "res_torque" in st.session_state:
            show_result(st.session_state.res_torque)

    elif tool == "轴径估算":
        c1, c2, c3 = st.columns(3)
        P = c1.number_input("功率 P（kW）", min_value=0.01, value=4.0, step=0.1, key="s_p")
        n = c2.number_input("转速 n（r/min）", min_value=1.0, value=960.0, step=10.0, key="s_n")
        cailiao = c3.selectbox("轴材料", ["45钢", "40Cr", "Q235"], key="s_mat")
        if st.button("估算轴径", key="btn_shaft"):
            r = zhou_jing(P, n, cailiao)
            add_record("轴径估算", {"功率 P (kW)": P, "转速 n (r/min)": n, "材料": cailiao}, r)
            st.session_state.res_shaft = r
        if "res_shaft" in st.session_state:
            show_result(st.session_state.res_shaft)
            st.caption("按扭转强度初估的最小直径，实际轴径还要考虑键槽、弯矩和结构。")

    elif tool == "平键":
        c1, c2 = st.columns(2)
        d = c1.number_input("轴径 d（mm）", min_value=1.0, value=20.0, step=1.0, key="k_d")
        Tm = c2.number_input("扭矩 T（N·m）", min_value=0.1, value=40.0, step=1.0, key="k_t")
        if st.button("选平键并校核", key="btn_key"):
            r = ping_jian(d, Tm * 1000)
            add_record("平键选择与校核", {"轴径 d (mm)": d, "扭矩 T (N·m)": Tm}, r)
            st.session_state.res_key = r
        if "res_key" in st.session_state:
            show_result(st.session_state.res_key)

    elif tool == "轴承寿命":
        c1, c2, c3, c4 = st.columns(4)
        C = c1.number_input("基本额定动载荷 C（kN）", min_value=0.01, value=19.5, step=0.1, key="b_c")
        Pb = c2.number_input("当量动载荷 P（kN）", min_value=0.01, value=3.0, step=0.1, key="b_p")
        nb = c3.number_input("转速 n（r/min）", min_value=1.0, value=960.0, step=10.0, key="b_n")
        lx = c4.selectbox("轴承类型", ["球轴承", "滚子轴承"], key="b_type")
        if st.button("计算轴承寿命", key="btn_bearing"):
            r = zhoucheng_shouming(C, Pb, nb, lx)
            add_record("轴承寿命", {"C (kN)": C, "P (kN)": Pb, "n (r/min)": nb, "轴承类型": lx}, r)
            st.session_state.res_bearing = r
        if "res_bearing" in st.session_state:
            show_result(st.session_state.res_bearing)

with tab_ai:
    if not st.session_state.api_key:
        st.info("👈 请先在左侧输入你自己的 DeepSeek API Key。免费计算器不需要 Key，随时可用。")
    else:
        if "messages" not in st.session_state:
            st.session_state.messages = [{"role": "system", "content": SYSTEM}]

        for m in st.session_state.messages:
            if m["role"] in ("user", "assistant") and m.get("content"):
                with st.chat_message(m["role"]):
                    st.write(m["content"])

        with st.form("ai_form", clear_on_submit=True):
            prompt = st.text_input("输入你的问题", placeholder="例如：轴径 20mm，扭矩 40N·m，选什么平键？")
            submitted = st.form_submit_button("发送")

        if submitted and prompt.strip():
            prompt = prompt.strip()
            st.session_state.messages.append({"role": "user", "content": prompt})
            with st.chat_message("user"):
                st.write(prompt)
            with st.chat_message("assistant"):
                with st.spinner("AI 思考中…"):
                    try:
                        answer, calls = ask_ai(st.session_state.messages, st.session_state.api_key)
                    except RuntimeError as e:
                        st.error(str(e))
                        st.stop()
                for name, args in calls:
                    st.caption(f"🔧 调用工具 {name}（{args}）")
                st.write(answer)
