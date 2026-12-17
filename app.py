import io
import json
import math
from datetime import datetime

import streamlit as st
from openai import OpenAI

st.set_page_config(page_title="机械设计 AI 助手", page_icon="⚙️", layout="centered")


# ---------- 访问密码（可选）：在 Streamlit Cloud 的 Secrets 里配置 APP_PASSWORD 才生效 ----------
def _get_secret(name):
    try:
        return st.secrets[name]
    except Exception:
        return None


_APP_PWD = _get_secret("APP_PASSWORD")
if _APP_PWD and not st.session_state.get("authed"):
    st.title("🔒 机械设计 AI 助手")
    st.caption("这个应用设置了访问密码。")
    pwd_in = st.text_input("请输入访问密码", type="password", key="gate_pwd")
    if st.button("进入", key="gate_btn"):
        if pwd_in == _APP_PWD:
            st.session_state.authed = True
            st.rerun()
        else:
            st.error("密码不对，请重试。")
    st.stop()


if "calc_records" not in st.session_state:
    st.session_state.calc_records = []


def add_record(title, params, result):
    """把一次计算记入『计算书』，供导出 Word 用。"""
    st.session_state.calc_records.append(
        {"title": title, "params": dict(params), "result": dict(result)}
    )


def fmt_val(v):
    if isinstance(v, dict):
        return "；".join(f"{k}: {vv}" for k, vv in v.items())
    return str(v)


def show_result(result):
    st.table([{"项目": k, "结果": fmt_val(v)} for k, v in result.items()])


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
    "用户要做整套课程设计、一键设计，或给出功率/转速/传动比让你设计传动方案时，"
    "必须调用 course_design 工具（plan 可选“单级”或“两级带传动”），再用简短中文总结关键结果。"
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
            row[1].text = fmt_val(v)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ================= 课程设计向导（不用 Key） =================
GEAR_ALLOW = {
    "45钢（调质）": {"sigmaH": 530.0, "sigmaF": 250.0},
    "40Cr（调质）": {"sigmaH": 600.0, "sigmaF": 300.0},
}
MODULE_LIST = [1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0]
PHI_A = 0.8        # 齿宽系数（软齿面对称布置）
K_LOAD = 1.3       # 载荷系数假定
Z1_DEFAULT = 24    # 小齿轮齿数
Z_MIN = 17         # 标准直齿不根切最少齿数
Y_FA_Y_SA = 4.2    # 小齿轮齿形系数×应力校正系数近似值
Z_H = 2.5          # 节点区域系数
Z_E = 189.8        # 弹性系数（钢对钢）
ETA_TOTAL = 0.97   # 单级圆柱齿轮传动效率（含轴承损失估算）


def gear_design(T1_Nmm, i_want, gear_mat):
    """按齿面接触+齿根弯曲强度，在标准模数表里选最小可用模数。"""
    z1 = Z1_DEFAULT
    z2 = max(Z_MIN, int(round(z1 * i_want)))
    i_act = z2 / z1
    u = i_act
    allow = GEAR_ALLOW[gear_mat]

    def check(m):
        d1 = m * z1
        a = m * (z1 + z2) / 2.0
        b2 = max(round(PHI_A * a), 8)
        sigma_h = Z_H * Z_E * math.sqrt(
            2 * K_LOAD * T1_Nmm * (u + 1) / (b2 * d1 ** 2 * u)
        )
        sigma_f = 2 * K_LOAD * T1_Nmm * Y_FA_Y_SA / (b2 * d1 * m)
        return d1, a, b2, sigma_h, sigma_f

    ok = None
    last = None
    for m in MODULE_LIST:
        d1, a, b2, sigma_h, sigma_f = check(m)
        last = (m, d1, a, b2, sigma_h, sigma_f)
        if sigma_h <= allow["sigmaH"] and sigma_f <= allow["sigmaF"]:
            ok = last
            break
    m, d1, a, b2, sigma_h, sigma_f = ok if ok else last
    passed = ok is not None
    return {
        "材料": gear_mat,
        "小齿轮齿数z1": z1,
        "大齿轮齿数z2": z2,
        "实际传动比i": round(i_act, 3),
        "模数m_mm": m,
        "小齿轮分度圆d1_mm": round(d1, 2),
        "大齿轮分度圆d2_mm": round(m * z2, 2),
        "中心距a_mm": round(a, 2),
        "大齿轮齿宽b2_mm": b2,
        "小齿轮齿宽b1_mm": b2 + 5,
        "接触应力σH_MPa": round(sigma_h, 1),
        "许用接触应力MPa": allow["sigmaH"],
        "齿根弯曲应力σF_MPa": round(sigma_f, 1),
        "许用弯曲应力MPa": allow["sigmaF"],
        "结论": "初选满足（按假定系数）" if passed else "最大模数仍不满足，需增大齿宽/换材料",
    }


def run_wizard(P, n1, i_want, shaft_mat, gear_mat, bearing_C, life_target):
    T1 = 9550000.0 * P / n1
    gd = gear_design(T1, i_want, gear_mat)
    i_act = gd["实际传动比i"]
    n2 = n1 / i_act
    P2 = P * ETA_TOTAL
    T2 = 9550000.0 * P2 / n2

    s1 = zhou_jing(P, n1, shaft_mat)
    s2 = zhou_jing(P2, n2, shaft_mat)
    d1_sh = int(math.ceil(s1["估算最小轴径d_mm"] * 1.05 / 5) * 5)  # 单键槽增大5%，取5的倍数
    d2_sh = int(math.ceil(s2["估算最小轴径d_mm"] * 1.05 / 5) * 5)
    k1 = ping_jian(d1_sh, T1)
    k2 = ping_jian(d2_sh, T2)

    d1_g = gd["小齿轮分度圆d1_mm"]
    d2_g = gd["大齿轮分度圆d2_mm"]
    Ft1 = 2 * T1 / d1_g
    Fr1 = Ft1 * math.tan(math.radians(20))
    Pb1 = 1.5 * Fr1 / 1000.0        # 当量动载荷粗略取径向力1.5倍，kN
    brg1 = zhoucheng_shouming(bearing_C, Pb1, n1, "球轴承")
    Ft2 = 2 * T2 / d2_g
    Fr2 = Ft2 * math.tan(math.radians(20))
    Pb2 = 1.5 * Fr2 / 1000.0
    brg2 = zhoucheng_shouming(bearing_C, Pb2, n2, "球轴承")

    return {
        "总体参数": {
            "输入功率P_kW": P,
            "输入转速n1_rpm": n1,
            "要求传动比i": i_want,
            "实际传动比i": round(i_act, 3),
            "输出转速n2_rpm": round(n2, 2),
            "输出功率P2_kW": round(P2, 3),
            "输入轴扭矩T1_Nm": round(T1 / 1000, 2),
            "输出轴扭矩T2_Nm": round(T2 / 1000, 2),
        },
        "齿轮设计": gd,
        "轴径估算": {
            "输入轴最小估算d_mm": s1["估算最小轴径d_mm"],
            "输入轴取用d_mm": d1_sh,
            "输出轴最小估算d_mm": s2["估算最小轴径d_mm"],
            "输出轴取用d_mm": d2_sh,
            "说明": "按扭转强度初估，考虑单键槽增大5%并取5mm整数倍；实际还要按弯扭合成和结构校核",
        },
        "平键（输入轴）": k1,
        "平键（输出轴）": k2,
        "轴承寿命（输入轴，球轴承）": {
            "径向力Fr_N": round(Fr1, 1),
            "当量动载荷P_kN": round(Pb1, 3),
            **brg1,
            "目标寿命h": life_target,
            "是否满足目标寿命": "是" if brg1["L10h_小时"] >= life_target else "否",
        },
        "轴承寿命（输出轴，球轴承）": {
            "径向力Fr_N": round(Fr2, 1),
            "当量动载荷P_kN": round(Pb2, 3),
            **brg2,
            "目标寿命h": life_target,
            "是否满足目标寿命": "是" if brg2["L10h_小时"] >= life_target else "否",
        },
    }


def run_wizard_two_stage(P, n0, i_total, shaft_mat, gear_mat, bearing_C, life_target, i_belt=2.0):
    """两级展开式圆柱齿轮减速器 + V带传动：分配传动比，依次算两级齿轮、三根轴、键、轴承。"""
    ETA_BELT = 0.96
    ETA_BEARING = 0.99
    ETA_STAGE = 0.97

    i_gear_total = i_total / i_belt
    i_low = math.sqrt(i_gear_total / 1.3)
    i_high = 1.3 * i_low
    z1 = Z1_DEFAULT
    z2h = max(Z_MIN, int(round(z1 * i_high)))
    z2l = max(Z_MIN, int(round(z1 * i_low)))
    i_high_act = z2h / z1
    i_low_act = z2l / z1
    i_total_act = i_belt * i_high_act * i_low_act

    nI = n0 / i_belt
    nII = nI / i_high_act
    nIII = nII / i_low_act
    P1 = P * ETA_BELT * ETA_BEARING
    P2 = P1 * ETA_STAGE * ETA_BEARING
    P3 = P2 * ETA_STAGE * ETA_BEARING
    T1 = 9550000.0 * P1 / nI
    T2 = 9550000.0 * P2 / nII
    T3 = 9550000.0 * P3 / nIII

    gd_h = gear_design(T1, i_high_act, gear_mat)
    gd_l = gear_design(T2, i_low_act, gear_mat)

    sI = zhou_jing(P1, nI, shaft_mat)
    sII = zhou_jing(P2, nII, shaft_mat)
    sIII = zhou_jing(P3, nIII, shaft_mat)
    dI = int(math.ceil(sI["估算最小轴径d_mm"] * 1.05 / 5) * 5)
    dII = int(math.ceil(sII["估算最小轴径d_mm"] * 1.10 / 5) * 5)   # 中间轴两个键槽 +10%
    dIII = int(math.ceil(sIII["估算最小轴径d_mm"] * 1.05 / 5) * 5)

    keyI = ping_jian(dI, T1)
    keyII = ping_jian(dII, T2)
    keyIII = ping_jian(dIII, T3)

    # 轴承受力估算（简化：Ft=2T/d，Fr=Ft·tan20°，当量动载荷≈1.5×径向力）
    Ft_h = 2 * T1 / gd_h["小齿轮分度圆d1_mm"]
    Fr_h = Ft_h * math.tan(math.radians(20))
    Ft_l = 2 * T2 / gd_l["小齿轮分度圆d1_mm"]
    Fr_l = Ft_l * math.tan(math.radians(20))
    PbI = 1.5 * Fr_h / 1000.0
    PbII = 1.5 * (Fr_h + Fr_l) / 1000.0
    PbIII = 1.5 * Fr_l / 1000.0
    brgI = zhoucheng_shouming(bearing_C, PbI, nI, "球轴承")
    brgII = zhoucheng_shouming(bearing_C, PbII, nII, "球轴承")
    brgIII = zhoucheng_shouming(bearing_C, PbIII, nIII, "球轴承")

    return {
        "传动比分配": {
            "总传动比i_total": i_total,
            "V带传动比i_belt": i_belt,
            "减速器总传动比i_gear": round(i_gear_total, 3),
            "高速级传动比i1（设计）": round(i_high, 3),
            "低速级传动比i2（设计）": round(i_low, 3),
            "高速级传动比i1（实际）": round(i_high_act, 3),
            "低速级传动比i2（实际）": round(i_low_act, 3),
            "总传动比（实际）": round(i_total_act, 3),
            "输出转速nIII_rpm": round(nIII, 2),
            "说明": "按展开式布置取 i1≈1.3·i2 使两级大齿轮直径接近；V带传动比可调",
        },
        "各轴参数": {
            "轴I转速rpm": round(nI, 2), "轴I功率kW": round(P1, 3), "轴I扭矩Nm": round(T1 / 1000, 2),
            "轴II转速rpm": round(nII, 2), "轴II功率kW": round(P2, 3), "轴II扭矩Nm": round(T2 / 1000, 2),
            "轴III转速rpm": round(nIII, 2), "轴III功率kW": round(P3, 3), "轴III扭矩Nm": round(T3 / 1000, 2),
            "假定效率": "带0.96，每级齿轮0.97，每对轴承0.99",
        },
        "高速级齿轮": gd_h,
        "低速级齿轮": gd_l,
        "轴径估算": {
            "轴I最小估算d_mm": sI["估算最小轴径d_mm"], "轴I取用d_mm": dI,
            "轴II最小估算d_mm": sII["估算最小轴径d_mm"], "轴II取用d_mm": dII,
            "轴III最小估算d_mm": sIII["估算最小轴径d_mm"], "轴III取用d_mm": dIII,
            "说明": "轴I/III单键槽增大5%，轴II两个键槽增大10%，取5mm整数倍；需按弯扭合成复核",
        },
        "平键（轴I 高速小齿轮）": keyI,
        "平键（轴II 高速大齿轮/低速小齿轮）": keyII,
        "平键（轴III 低速大齿轮）": keyIII,
        "轴承寿命（轴I）": {
            "径向力Fr_N": round(Fr_h, 1), "当量动载荷P_kN": round(PbI, 3), **brgI,
            "目标寿命h": life_target,
            "是否满足目标寿命": "是" if brgI["L10h_小时"] >= life_target else "否",
        },
        "轴承寿命（轴II）": {
            "径向力Fr_N": round(Fr_h + Fr_l, 1), "当量动载荷P_kN": round(PbII, 3), **brgII,
            "目标寿命h": life_target,
            "是否满足目标寿命": "是" if brgII["L10h_小时"] >= life_target else "否",
        },
        "轴承寿命（轴III）": {
            "径向力Fr_N": round(Fr_l, 1), "当量动载荷P_kN": round(PbIII, 3), **brgIII,
            "目标寿命h": life_target,
            "是否满足目标寿命": "是" if brgIII["L10h_小时"] >= life_target else "否",
        },
    }


def course_design(P, n1, i, plan="单级", shaft_mat="45钢", gear_mat="45钢（调质）",
                  bearing_C=19.5, life_target=20000, i_belt=2.0):
    """给 AI 用的“一键设计”工具：plan 选 '单级' 或 '两级带传动'。"""
    if "两级" in str(plan):
        return run_wizard_two_stage(P, n1, i, shaft_mat, gear_mat, bearing_C, life_target, i_belt)
    return run_wizard(P, n1, i, shaft_mat, gear_mat, bearing_C, life_target)


FUNCS["course_design"] = course_design
tools.append({
    "type": "function",
    "function": {
        "name": "course_design",
        "description": "一键完成机械设计课程设计：单级圆柱齿轮减速器，或两级展开式圆柱齿轮减速器+V带传动。输入功率kW、输入/电机转速r/min、总传动比，返回传动比分配、各轴参数、两级齿轮设计、轴径、平键、轴承寿命。",
        "parameters": {
            "type": "object",
            "properties": {
                "P": {"type": "number", "description": "输入功率，kW"},
                "n1": {"type": "number", "description": "输入/电机转速，r/min"},
                "i": {"type": "number", "description": "总传动比"},
                "plan": {"type": "string", "description": "传动方案", "enum": ["单级", "两级带传动"]},
                "shaft_mat": {"type": "string", "description": "轴材料", "enum": ["45钢", "40Cr", "Q235"]},
                "gear_mat": {"type": "string", "description": "齿轮材料", "enum": ["45钢（调质）", "40Cr（调质）"]},
                "bearing_C": {"type": "number", "description": "轴承基本额定动载荷，kN，默认19.5"},
                "life_target": {"type": "number", "description": "目标轴承寿命，h，默认20000"},
                "i_belt": {"type": "number", "description": "两级方案中的V带传动比，默认2.0"},
            },
            "required": ["P", "n1", "i"],
        },
    },
})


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

st.title("⚙️ 机械设计 AI 助手")
st.caption("齿轮 · 扭矩 · 轴径 · 平键 · 轴承寿命 ｜ 免费计算器不用 Key，AI 问答用你自己的 Key")

tab_calc, tab_wizard, tab_ai = st.tabs(
    ["🧮 免费计算器（不用 Key）", "🧭 课程设计向导（不用 Key）", "💬 AI 问答（填自己的 Key）"]
)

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

with tab_wizard:
    st.caption(
        "输入功率、转速、传动比，一键跑完整套设计。两种方案：单级圆柱齿轮减速器，或"
        "两级展开式减速器 + V带传动（含传动比分配）。每一步都会自动写入左侧『计算书』，可导出 Word。"
    )
    w1, w2, w3, w4 = st.columns(4)
    plan = w1.selectbox(
        "传动方案",
        ["单级圆柱齿轮减速器", "两级展开式减速器 + V带传动"],
        key="w_plan",
    )
    Pw = w2.number_input("输入功率 P（kW）", min_value=0.01, value=4.0, step=0.1, key="w_p")
    n1w = w3.number_input("输入转速 n1（r/min）", min_value=1.0, value=960.0, step=10.0, key="w_n")
    iw = w4.number_input("要求总传动比 i", min_value=0.5, value=3.0, step=0.1, key="w_i")
    w5, w6, w7, w8 = st.columns(4)
    shaft_mat = w5.selectbox("轴材料", ["45钢", "40Cr", "Q235"], key="w_shaft")
    gear_mat = w6.selectbox("齿轮材料", ["45钢（调质）", "40Cr（调质）"], key="w_gear")
    Cb = w7.number_input("轴承基本额定动载荷 C（kN）", min_value=1.0, value=19.5, step=0.5, key="w_c")
    lifew = w8.number_input("目标轴承寿命（h）", min_value=1000, value=20000, step=1000, key="w_life")
    i_belt = 2.0
    if "两级" in plan:
        i_belt = st.number_input(
            "V带传动比 i_belt（1.5~3 常用）", min_value=1.0, max_value=5.0, value=2.0, step=0.1, key="w_ibelt"
        )
    st.caption(
        "简化假定：φa=0.8、K=1.3、Z_H=2.5、Z_E=189.8、YFa·YSa=4.2、"
        "单级效率0.97；两级方案效率按带0.96/每级齿轮0.97/每对轴承0.99、"
        "轴承当量动载荷≈1.5×径向力、许用应力按材料常用值假定。结果仅作课程设计初稿，最终以教材/规范为准。"
    )
    if st.button("🚀 一键完成课程设计", key="btn_wizard"):
        if "两级" in plan:
            res = run_wizard_two_stage(Pw, n1w, iw, shaft_mat, gear_mat, Cb, lifew, i_belt)
        else:
            res = run_wizard(Pw, n1w, iw, shaft_mat, gear_mat, Cb, lifew)
        st.session_state.res_wizard = res
        params = {
            "传动方案": plan, "输入功率P(kW)": Pw, "输入转速n1(r/min)": n1w,
            "要求总传动比i": iw, "轴材料": shaft_mat, "齿轮材料": gear_mat,
            "轴承C(kN)": Cb, "目标寿命h": lifew,
        }
        if "两级" in plan:
            params["V带传动比"] = i_belt
        for title, data in res.items():
            add_record(f"课程设计·{title}", params, data)

    if "res_wizard" in st.session_state:
        rw = st.session_state.res_wizard
        for title, data in rw.items():
            st.markdown(f"**{title}**")
            show_result(data)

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

# 计算书放在脚本最后渲染：这样刚算完的那次记录，在同一轮就会出现在侧边栏里
with st.sidebar:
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
