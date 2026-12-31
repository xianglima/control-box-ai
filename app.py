import os
import sys
import subprocess

# 支援直接執行 `python app.py` 或在 IDLE 按 F5 自動啟動 Streamlit 網頁
if __name__ == "__main__" and not os.environ.get("ST_AUTO_LAUNCHED"):
    try:
        from streamlit.runtime import exists as _st_exists
        _in_st = _st_exists()
    except Exception:
        _in_st = False
    if not _in_st:
        _env = os.environ.copy()
        _env["ST_AUTO_LAUNCHED"] = "1"
        subprocess.run([sys.executable, "-m", "streamlit", "run", os.path.abspath(__file__)], env=_env)
        sys.exit(0)

import io
import re
import glob
import json
import copy
import html
import ezdxf
import pandas as pd
import streamlit as st
from pypdf import PdfReader
from google import genai
from google.genai import types

try:
    import plotly.graph_objects as go
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False

st.set_page_config(page_title="重電控制箱智慧輔助系統", layout="wide")
MODEL_NAME = "gemini-3.5-flash-lite"

# =========================================================
# 0. 參數預設值與狀態管理
# =========================================================
MAIN_POWER_OPTS = ["AC 220V", "AC 380V", "AC 440V", "AC 480V"]
ICU_OPTS = [5, 10, 15, 25, 30, 50]
AC_CTRL_OPTS = ["AC 220V", "AC 110V"]
DC_CTRL_OPTS = ["無", "DC 125V", "DC 110V"]
COOLING_MODE_OPTS = ["冷卻風扇 (ONAF)", "油泵冷卻 (OFWF)"]
MS_BRAND_OPTS = ["士林電機 (MS-P系列)", "東元電機 (U系列)", "三菱電機 (MS-T系列)"]
BCT_POLE_OPTS = [2, 3, 5]
TB_BRAND_OPTS = ["進口 PHOENIX CONTACT", "國產 山河電機"]
REV_OPTS = ["Rev.A", "Rev.B", "Rev.C"]

DEFAULTS = {
    "w_main_power": "AC 220V", "w_req_icu": 15, "w_ac_ctrl": "AC 220V", "w_dc_ctrl": "無",
    "w_cooling_mode": "冷卻風扇 (ONAF)", "w_fan_total": 4, "w_fan_fla": 1.8, "w_fan_lra": 5.0,
    "w_ms_brand": "士林電機 (MS-P系列)", "w_bct_sets": 3, "w_bct_poles": 5,
    "w_has_oltc": False, "w_has_oil_filter": False, "w_has_heater": True,
    "w_has_rtd": False, "w_rtd_ch": 4, "w_has_ol_alarm": True, "w_has_phase_prot": True,
    "w_alarm_points": 12, "w_tb_brand": "進口 PHOENIX CONTACT", "w_rev_tag": "Rev.A",
    "w_inject_err": False, "w_has_sl_r": True, "w_has_sl_g": True, "w_has_sl_y": True,
    "w_has_fl": True, "w_has_door_sw": True,
}

for k, v in DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v
for lk in ("custom_items", "deleted_tags", "state_history", "ai_chat_log"):
    if lk not in st.session_state:
        st.session_state[lk] = []
if "modified_items" not in st.session_state:
    st.session_state["modified_items"] = {}

def take_snapshot():
    snap = {k: st.session_state[k] for k in DEFAULTS}
    snap["custom_items"] = copy.deepcopy(st.session_state["custom_items"])
    snap["deleted_tags"] = copy.deepcopy(st.session_state["deleted_tags"])
    snap["modified_items"] = copy.deepcopy(st.session_state["modified_items"])
    return snap

def restore_snapshot(snap: dict):
    for k in DEFAULTS:
        if k in snap:
            st.session_state[k] = snap[k]
    st.session_state["custom_items"] = copy.deepcopy(snap.get("custom_items", []))
    st.session_state["deleted_tags"] = copy.deepcopy(snap.get("deleted_tags", []))
    st.session_state["modified_items"] = copy.deepcopy(snap.get("modified_items", {}))

def esc(text) -> str:
    return html.escape(str(text))

# =========================================================
# 1. 公開型錄資料庫
# =========================================================
MCCB_CATALOG = [
    {"brand": "士林電機", "model": "NF50-CN",   "af": 50,  "icu_220": 5,  "icu_380": 2.5, "icu_440": 2.5, "icu_480": 2.5, "dim_2p": "50×130×68", "dim_3p": "75×130×68", "mto": False, "days": 5},
    {"brand": "士林電機", "model": "NF50-HN",   "af": 50,  "icu_220": 25, "icu_380": 15,  "icu_440": 10,  "icu_480": 10,  "dim_2p": "50×130×68", "dim_3p": "75×130×68", "mto": True,  "days": 14},
    {"brand": "士林電機", "model": "NF100-SN",  "af": 100, "icu_220": 25, "icu_380": 15,  "icu_440": 10,  "icu_480": 10,  "dim_2p": "50×130×68", "dim_3p": "75×130×68", "mto": False, "days": 7},
    {"brand": "士林電機", "model": "NF125-SN",  "af": 125, "icu_220": 30, "icu_380": 22,  "icu_440": 15,  "icu_480": 15,  "dim_2p": "60×155×68", "dim_3p": "90×155×68", "mto": False, "days": 7},
    {"brand": "士林電機", "model": "NF125-HN",  "af": 125, "icu_220": 50, "icu_380": 30,  "icu_440": 25,  "icu_480": 25,  "dim_2p": "60×155×68", "dim_3p": "90×155×68", "mto": False, "days": 10},
    {"brand": "三菱電機", "model": "NF125-HV",  "af": 125, "icu_220": 65, "icu_380": 50,  "icu_440": 30,  "icu_480": 30,  "dim_2p": "60×155×86", "dim_3p": "90×155×86", "mto": True,  "days": 21},
    {"brand": "三菱電機", "model": "NF125-HGV", "af": 125, "icu_220": 85, "icu_380": 65,  "icu_440": 50,  "icu_480": 50,  "dim_2p": "60×155×86", "dim_3p": "90×155×86", "mto": True,  "days": 28},
]

PT_CATALOG = [
    {"model": "EL-KFA", "va": 50,   "kg": 2.0,  "dim": "90×92×81",    "days": 10},
    {"model": "EL-RFA", "va": 100,  "kg": 2.6,  "dim": "102×102×95",  "days": 10},
    {"model": "EL-YFA", "va": 150,  "kg": 3.2,  "dim": "105×102×94",  "days": 12},
    {"model": "EL-ZFA", "va": 200,  "kg": 4.5,  "dim": "111×109×100", "days": 12},
    {"model": "EL-NFA", "va": 250,  "kg": 4.6,  "dim": "112×109×90",  "days": 14},
    {"model": "EL-DFA", "va": 300,  "kg": 5.6,  "dim": "121×117×95",  "days": 14},
    {"model": "EL-SFA", "va": 500,  "kg": 7.5,  "dim": "138×131×100", "days": 14},
    {"model": "EL-LFA", "va": 600,  "kg": 8.3,  "dim": "138×131×120", "days": 14},
    {"model": "EL-FFA", "va": 750,  "kg": 9.3,  "dim": "138×131×130", "days": 18},
    {"model": "EL-AFA", "va": 1000, "kg": 12.5, "dim": "168×167×137", "days": 21},
]

SHIHLIN_TH = [(0.10, 0.16, "0.1-0.16A"), (0.19, 0.31, "0.19-0.31A"), (0.30, 0.50, "0.3-0.5A"), (0.45, 0.75, "0.45-0.75A"), (0.70, 1.10, "0.7-1.1A"), (0.90, 1.50, "0.9-1.5A"), (1.30, 2.10, "1.3-2.1A"), (1.60, 2.60, "1.6-2.6A"), (2.50, 4.10, "2.5-4.1A"), (3.40, 5.40, "3.4-5.4A"), (5.00, 8.00, "5.0-8.0A"), (7.00, 11.0, "7.0-11.0A"), (9.00, 13.0, "9.0-13.0A"), (12.0, 18.0, "12.0-18.0A"), (17.0, 24.0, "17.0-24.0A")]
TECO_TH = [(0.10, 0.16, "0.1-0.16A"), (0.16, 0.25, "0.16-0.25A"), (0.25, 0.40, "0.25-0.4A"), (0.35, 0.50, "0.35-0.5A"), (0.45, 0.63, "0.45-0.63A"), (0.55, 0.80, "0.55-0.8A"), (0.75, 1.00, "0.75-1.0A"), (0.90, 1.30, "0.9-1.3A"), (1.10, 1.60, "1.1-1.6A"), (1.40, 2.00, "1.4-2.0A"), (1.80, 2.50, "1.8-2.5A"), (2.30, 3.20, "2.3-3.2A"), (2.90, 4.00, "2.9-4.0A"), (3.50, 4.80, "3.5-4.8A"), (4.50, 6.30, "4.5-6.3A"), (5.50, 7.50, "5.5-7.5A"), (7.20, 10.0, "7.2-10.0A"), (9.00, 12.5, "9.0-12.5A"), (11.3, 16.0, "11.3-16.0A"), (15.0, 20.0, "15.0-20.0A"), (17.5, 21.5, "17.5-21.5A")]
MITSU_TH = [(0.10, 0.16, "0.1-0.16A"), (0.14, 0.22, "0.14-0.22A"), (0.20, 0.32, "0.2-0.32A"), (0.28, 0.42, "0.28-0.42A"), (0.40, 0.60, "0.4-0.6A"), (0.55, 0.85, "0.55-0.85A"), (0.70, 1.10, "0.7-1.1A"), (1.00, 1.60, "1.0-1.6A"), (1.40, 2.00, "1.4-2.0A"), (1.70, 2.50, "1.7-2.5A"), (2.00, 3.00, "2.0-3.0A"), (2.80, 4.40, "2.8-4.4A"), (4.00, 6.00, "4.0-6.0A"), (5.20, 8.00, "5.2-8.0A"), (7.00, 11.0, "7.0-11.0A"), (9.00, 13.0, "9.0-13.0A"), (12.0, 18.0, "12.0-18.0A"), (18.0, 26.0, "18.0-26.0A")]

ALT_DATABASE = {
    "MSO-P12(S)": {"alt_brand": "三菱電機 / 東元電機", "alt_model": "三菱 MSO-T12 (W/TH-T18) 或 東元 CU-12 + RHU-10/1", "alt_lead_days": 7, "note": "三菱 MSO-T12 寬度 45mm、線圈常時僅 7VA 且附防指觸蓋板。"},
    "MSO-P16(S)": {"alt_brand": "三菱電機 / 東元電機", "alt_model": "三菱 MSO-T20 (W/TH-T18) 或 東元 CU-16 + RHU-10/1", "alt_lead_days": 7, "note": "三菱 MSO-T20 於 AC 440V 達 18A/7.5kW。"},
    "MSO-P21(S)": {"alt_brand": "三菱電機 / 東元電機", "alt_model": "三菱 MSO-T25 (W/TH-T25) 或 東元 CU-18 + RHU-10/1", "alt_lead_days": 7, "note": "三菱 MSO-T25 標配 2a2b 輔助接點。"},
    "CU-12 + RHU-10/1": {"alt_brand": "士林電機 / 三菱電機", "alt_model": "士林 MSO-P12(S) 或 三菱 MSO-T12", "alt_lead_days": 7, "note": "輔助接點同為 1a1b，線圈耗電更低。"},
    "MSO-T12": {"alt_brand": "士林電機（國產標準品）", "alt_model": "MSO-P12(S) W/TH-P12PP(S)", "alt_lead_days": 7, "note": "改用國產士林標準品可縮短交期與成本。"},
    "MSO-T20": {"alt_brand": "士林電機（國產標準品）", "alt_model": "MSO-P16(S) W/TH-P20PP(S)", "alt_lead_days": 7, "note": "國產標準庫存品。"},
    "NF50-HN": {"alt_brand": "士林電機（標準庫存品）", "alt_model": "NF100-SN (3P 100AF 15AT)", "alt_lead_days": 7, "note": "外型尺寸完全相同（75×130×68mm），免改開孔。"},
    "NF125-HV": {"alt_brand": "士林電機（高啟斷系列）", "alt_model": "NF125-HT (3P 125AF 480V 50kA)", "alt_lead_days": 14, "note": "可縮短日系進口交期。"},
    "NF125-HGV": {"alt_brand": "士林電機（高啟斷系列）", "alt_model": "NF125-HT (3P 125AF 480V 50kA)", "alt_lead_days": 14, "note": "480V 啟斷容量同達 50kA。"},
    "APR-4": {"alt_brand": "山河電機 / 歐姆龍", "alt_model": "山河 SPR-3 或 OMRON K8AK-PH1", "alt_lead_days": 5, "note": "山河 SPR-3 交期僅 5 天。"},
    "URTK/S": {"alt_brand": "山河電機", "alt_model": "SCTS-102 (AC 600V 30A 12P 整組式)", "alt_lead_days": 5, "note": "改用國產山河 SCTS-102 可縮短近 4 週進口交期，注意盤內固定孔位。"},
    "UDK 4": {"alt_brand": "山河電機", "alt_model": "SLB-30A (AC 600V 30A 1P 組合式)", "alt_lead_days": 5, "note": "國產標準品，可省下近 3 週交期。"},
    "RAU-4": {"alt_brand": "三菱電機", "alt_model": "SR-T5 (4a1b, 43×75×78mm, 7VA)", "alt_lead_days": 10, "note": "標配防指觸端子蓋板，線圈耗電更低。"},
}

def pick_mccb(voltage: str, req_icu: int, poles: int = 3):
    key = "icu_480" if "480" in voltage else ("icu_440" if "440" in voltage else ("icu_380" if "380" in voltage else "icu_220"))
    for item in MCCB_CATALOG:
        if item[key] >= req_icu:
            dim = item["dim_3p"] if poles == 3 else item["dim_2p"]
            return item["brand"], item["model"], item["af"], item[key], dim, ("【訂貨式/進口】" if item["mto"] else "標準品"), item["days"]
    last = MCCB_CATALOG[-1]
    return last["brand"], last["model"], last["af"], last[key], last["dim_3p"], "【訂貨式/進口】", last["days"]

def pick_pt(min_va: float):
    for item in PT_CATALOG:
        if item["va"] >= min_va:
            return item
    return PT_CATALOG[-1]

def pick_magnetic_switch(brand: str, fla: float, main_v: str, ctrl_v: str):
    if brand == "士林電機 (MS-P系列)":
        th = next((l for lo, hi, l in SHIHLIN_TH if lo <= fla <= hi), "17.0-24.0A")
        m, t, c, d = ("MSO-P12(S)", "TH-P12PP(S)", "1a1b", "45×118×84") if fla <= 9 else (("MSO-P16(S)", "TH-P20PP(S)", "1a1b", "45×124×84") if fla <= 12 else ("MSO-P21(S)", "TH-P20PP(S)", "1a1b", "56×132×92"))
        return "士林電機", m, th, f"3P {main_v} / Coil {ctrl_v} ({c}) / W/{t} {th}", 11.0, 55.0, 7, d
    elif brand == "三菱電機 (MS-T系列)":
        th = next((l for lo, hi, l in MITSU_TH if lo <= fla <= hi), "18.0-26.0A")
        if fla <= 9:
            m, t, c, hv, iv, d, dy = "MSO-T12", "TH-T18", "1a1b", 7.0, 45.0, "45×115×79", 10
        elif fla <= 18:
            m, t, c, hv, iv, d, dy = "MSO-T20", "TH-T18", "1a1b", 7.0, 45.0, "45×115×79", 10
        elif fla <= 20:
            m, t, c, hv, iv, d, dy = "MSO-T21", "TH-T25", "2a2b", 7.0, 75.0, "63×128×82", 12
        else:
            m, t, c, hv, iv, d, dy = "MSO-T25", "TH-T25", "2a2b", 7.0, 75.0, "63×128×82", 12
        return "三菱電機", m, th, f"3P {main_v} / Coil {ctrl_v} ({c}, 防指觸) / W/{t} {th}", hv, iv, dy, d
    else:
        th = next((l for lo, hi, l in TECO_TH if lo <= fla <= hi), "17.5-21.5A")
        m, c, d = ("CU-12 + RHU-10/1", "3A1a1b", "45×120×88") if fla <= 11 else (("CU-16 + RHU-10/1", "3A1a1b", "45×120×88") if fla <= 15 else ("CU-18 + RHU-10/1", "3A1a1b", "56×128×95"))
        return "東元電機", m, th, f"3P {main_v} / Coil {ctrl_v} ({c}) / 欠相保護(G) {th}", 12.0, 70.0, 7, d

# =========================================================
# 2. RAG 知識庫與器材分類 / 逐 P 端子台引擎
# =========================================================
@st.cache_data(show_spinner="正在建立型錄文字索引...")
def load_catalog_pages(folder_path: str):
    pages = []
    for path in sorted(glob.glob(os.path.join(folder_path, "*.pdf"))):
        fname = os.path.basename(path)
        try:
            reader = PdfReader(path)
            for idx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages.append({"source": fname, "page": idx, "text": txt})
        except Exception as e:
            pages.append({"source": fname, "page": 0, "text": f"讀取失敗: {e}"})
    return pages

def retrieve_relevant_pages(query: str, pages: list, top_k: int = 6):
    q_up = query.upper()
    eng = re.findall(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", q_up)
    zh = "".join(re.findall(r"[\u4e00-\u9fff]+", query))
    bgs = [zh[i:i+2] for i in range(len(zh) - 1)] if len(zh) >= 2 else ([zh] if zh else [])
    scored = []
    for p in pages:
        tu = p["text"].upper()
        sc = sum(10.0 for t in eng if len(t) >= 2 and t in tu) + sum(2.0 for b in bgs if b in p["text"])
        if sc > 0:
            scored.append((sc, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:top_k]]

def classify_bom_zones(df: pd.DataFrame):
    zones = {"power_mccb": [], "door_panel": [], "internal_ctrl": [], "terminals": [], "custom": []}
    for _, r in df.iterrows():
        name, tag = str(r["名稱"]), str(r["代號"])
        rec = {"name": name, "tag": tag, "brand": str(r["廠牌"]), "model": str(r["型式"]), "spec": str(r["規格（依據公開型錄）"]), "qty": int(r["數量"]), "dim": str(r["尺寸 W×H×D(mm)"])}
        if name.startswith("【客製追加】"):
            zones["custom"].append(rec)
        elif "端子台" in name or "橋接桿" in name or tag.startswith("TB"):
            zones["terminals"].append(rec)
        elif any(k in name for k in ["指示燈", "按鈕", "切換開關", "故障指示器"]):
            zones["door_panel"].append(rec)
        elif any(k in name for k in ["無熔絲斷路器", "比壓器"]):
            zones["power_mccb"].append(rec)
        else:
            zones["internal_ctrl"].append(rec)
    return zones

def build_terminal_schedule(cfg: dict, custom_items: list, bct_sets: int, bct_poles: int, alarm_points: int, tb_brand: str):
    tb1_rows, bct_rows = [], []
    p1 = 1
    def add_tb1(wire, inner, outer, gauge, note=""):
        nonlocal p1
        tb1_rows.append({"端子台": "TB1", "編號(P)": f"TB1-{p1}", "線號": wire, "盤內接點": inner, "盤外/現場去向": outer, "建議線徑": gauge, "備註": note})
        p1 += 1

    for ph, pin in [("R", "52M-1"), ("S", "52M-3"), ("T", "52M-5")]:
        add_tb1(ph, pin, f"外部主電源 3Ø {cfg['main_power']}", "PVC 3.5mm²", "主電源進線")
    add_tb1("G", "箱體接地銅排", "外部大地接地線", "PVC 5.5mm²", "保護接地")

    fan_n = cfg["fan_total"]
    is_pump = (cfg["cooling_mode"] == "油泵冷卻 (OFWF)")
    m_pre = "冷卻油泵 OP" if is_pump else "冷卻風扇 M"
    for i in range(1, fan_n + 1):
        for ph, tp in [("R", "2/T1"), ("S", "4/T2"), ("T", "6/T3")]:
            add_tb1(f"{i}F{ph}", f"TH-RY{i} ({tp})", f"{m_pre}{i} 電源", "PVC 3.5mm²", f"FLA {cfg['fan_fla']}A")
    if fan_n > 0:
        add_tb1("E1", "COS1-4 (Y2)", "變壓器針盤溫度計 (11)", "PVC 2.0mm²", "自動啟動接點")
        add_tb1("E2", "X1-A1 (Y5)", "變壓器針盤溫度計 (14)", "PVC 2.0mm²", "自動啟動接點")
        if is_pump:
            for w, i_s, o_s in [("OF1", "T1 延時警報", "油流計 (COM)"), ("OF2", "油流警報輸入", "油流計 (NO)"), ("WF1", "T1 延時警報", "水流計 (COM)"), ("WF2", "水流警報輸入", "水流計 (NO)")]:
                add_tb1(w, i_s, o_s, "PVC 2.0mm²", "油/水流監測")

    if cfg["has_ol_alarm"] and fan_n > 0:
        add_tb1("49X-1", "49X (NO-1)", "遠端 SCADA (馬達超載)", "PVC 2.0mm²", "乾接點")
        add_tb1("49X-2", "49X (NO-2)", "遠端 SCADA (馬達超載)", "PVC 2.0mm²", "乾接點")
    if cfg["has_phase_prot"]:
        add_tb1("47-1", "47/APR (1)", "遠端 SCADA (三相欠相)", "PVC 2.0mm²", "故障乾接點")
        add_tb1("47-2", "47/APR (4)", "遠端 SCADA (三相欠相)", "PVC 2.0mm²", "故障乾接點")
    if cfg["has_oil_filter"]:
        for ph, pin in [("FR", "8F-2"), ("FS", "8F-4"), ("FT", "8F-6")]:
            add_tb1(ph, pin, "活線濾油機電源", "PVC 3.5mm²", "選配迴路")
    if cfg["has_oltc"]:
        for ph, pin in [("LR", "80L-2"), ("LS", "80L-4"), ("LT", "80L-6")]:
            add_tb1(ph, pin, "OLTC 馬達電源", "PVC 3.5mm²", "SH-06")
        for w, inn, out in [("OL-COM", "43R 遠端共用", "遠端控制盤 (COM)"), ("OL-UP", "7-24LR 升壓", "遠端控制盤 (RAISE)"), ("OL-DN", "7-24LR 降壓", "遠端控制盤 (LOWER)"), ("OL-48T1", "48T-1", "遠端監控 (OLTC 逾時)"), ("OL-48T2", "48T-3", "遠端監控 (OLTC 逾時)")]:
            add_tb1(w, inn, out, "PVC 2.0mm²", "SH-06")
    if cfg["has_rtd"] and cfg["rtd_ch"] > 0:
        for ch in range(1, cfg["rtd_ch"] + 1):
            add_tb1(f"RTD{ch}-A", f"T-TRD#{ch} (Pin 1)", f"PT100 #{ch} (A線)", "遮蔽線 1.25mm²", "三線式測溫")
            add_tb1(f"RTD{ch}-B", f"T-TRD#{ch} (Pin 2)", f"PT100 #{ch} (B線)", "遮蔽線 1.25mm²", "三線式測溫")
            add_tb1(f"RTD{ch}-b", f"T-TRD#{ch} (Pin 4)", f"PT100 #{ch} (b線)", "遮蔽線 1.25mm²", "三線式測溫")
            add_tb1(f"mA{ch}+", f"T-TRD#{ch} (Pin 7)", f"SCADA AI #{ch} (+)", "遮蔽對絞線", "4~20mA")
            add_tb1(f"mA{ch}-", f"T-TRD#{ch} (Pin 8)", f"SCADA AI #{ch} (-)", "遮蔽對絞線", "4~20mA")
        add_tb1("EC", "遮蔽層隔離接地", "單端接地銅排 (EC)", "PVC 2.0mm²", "抗雜訊隔離")
    if cfg["dc_ctrl"] != "無":
        add_tb1("DC+", "8D 一次側 (+)", f"外部直流 {cfg['dc_ctrl']} (+)", "PVC 2.0mm²", "SH-07")
        add_tb1("DC-", "8D 一次側 (-)", f"外部直流 {cfg['dc_ctrl']} (-)", "PVC 2.0mm²", "SH-07")
    if alarm_points > 0:
        add_tb1("ALM-C1", "30-x 共用正端", "變壓器本體保護接點共用端", "PVC 2.0mm²", "SH-07")
        std_alm = ["油溫過高(26O)", "繞組溫高(26W)", "油位異常(33Q)", "釋壓閥(63P)", "布氏電驛(96B)", "冷卻故障", "欠相/超載集合"]
        for i in range(1, alarm_points + 1):
            desc = std_alm[i - 1] if i <= len(std_alm) else f"預留保護警報點 #{i}"
            add_tb1(f"30-{i}", f"故障指示器 30-{i}", f"現場 {desc}", "PVC 2.0mm²", "SH-07")
        add_tb1("ALM-R1", "AX / 30-x (a2)", "遠端集合警報 (COM)", "PVC 2.0mm²", "SH-07")
        add_tb1("ALM-R2", "AX / 30-x (a2)", "遠端集合警報 (NO)", "PVC 2.0mm²", "SH-07")
    for ci in custom_items:
        ct, cn = ci.get("tag") or "OPT", ci.get("name") or "客製元件"
        add_tb1(f"{ct}-1", f"{ct} 端子 1", f"【客製】{cn} 外部接線", "PVC 2.0mm²", "AI 追加")
        add_tb1(f"{ct}-2", f"{ct} 端子 2", f"【客製】{cn} 外部接線", "PVC 2.0mm²", "AI 追加")
    for sp in range(1, 5):
        add_tb1(f"SP-{sp}", "空 (預留)", "預留備用端子", "-", "SPARE")

    bct_name = "TB4 (BCT)" if tb_brand == "進口 PHOENIX CONTACT" else "TBA (BCT)"
    p4 = 1
    if bct_sets > 0 and bct_poles > 0:
        for s in range(1, bct_sets + 1):
            for k in range(1, bct_poles + 1):
                bct_rows.append({"端子台": bct_name, "編號(P)": f"{bct_name.split()[0]}-{p4}", "線號": f"CT{s}-{k}", "盤內接點": f"BCT #{s} 抽頭 K{k}", "盤外/現場去向": f"保護電驛 / 電表盤 CT#{s}", "建議線徑": "PVC 3.5mm² (CT專用)", "備註": "附短路保護" if k == 1 else "短路型端子"})
                p4 += 1
        bct_rows.append({"端子台": bct_name, "編號(P)": f"{bct_name.split()[0]}-{p4}", "線號": "CT-G", "盤內接點": "BCT 接地短接點", "盤外/現場去向": "箱體接地銅排", "建議線徑": "PVC 3.5mm²", "備註": "CT 一點接地"})

    return pd.DataFrame(tb1_rows + bct_rows), len(tb1_rows), len(bct_rows)

# =========================================================
# 3. SVG 符號與五頁圖面繪製 (SH-04 ~ SH-08)
# =========================================================
def svg_no(x, y, lbl="", pins=("", ""), col="#0f172a"):
    return f'<line x1="{x}" y1="{y-14}" x2="{x}" y2="{y-5}" stroke="{col}" stroke-width="1.8"/><line x1="{x-8}" y1="{y-5}" x2="{x+8}" y2="{y-5}" stroke="{col}" stroke-width="1.8"/><line x1="{x-8}" y1="{y+5}" x2="{x+8}" y2="{y+5}" stroke="{col}" stroke-width="1.8"/><line x1="{x}" y1="{y+5}" x2="{x}" y2="{y+14}" stroke="{col}" stroke-width="1.8"/><text x="{x-11}" y="{y-6}" text-anchor="end" font-size="8.5" fill="#64748b">{esc(pins[0])}</text><text x="{x-11}" y="{y+11}" text-anchor="end" font-size="8.5" fill="#64748b">{esc(pins[1])}</text><text x="{x+12}" y="{y+4}" font-size="9.5" font-weight="bold" fill="{col}">{esc(lbl)}</text>'

def svg_nc(x, y, lbl="", pins=("", ""), col="#0f172a"):
    return f'<line x1="{x}" y1="{y-14}" x2="{x}" y2="{y-5}" stroke="{col}" stroke-width="1.8"/><line x1="{x-8}" y1="{y-5}" x2="{x+8}" y2="{y-5}" stroke="{col}" stroke-width="1.8"/><line x1="{x-8}" y1="{y+5}" x2="{x+8}" y2="{y+5}" stroke="{col}" stroke-width="1.8"/><line x1="{x-7}" y1="{y+9}" x2="{x+7}" y2="{y-9}" stroke="{col}" stroke-width="1.6"/><line x1="{x}" y1="{y+5}" x2="{x}" y2="{y+14}" stroke="{col}" stroke-width="1.8"/><text x="{x-11}" y="{y-6}" text-anchor="end" font-size="8.5" fill="#64748b">{esc(pins[0])}</text><text x="{x-11}" y="{y+11}" text-anchor="end" font-size="8.5" fill="#64748b">{esc(pins[1])}</text><text x="{x+12}" y="{y+4}" font-size="9.5" font-weight="bold" fill="{col}">{esc(lbl)}</text>'

def svg_coil(x, y, lbl, sub="", stroke="#0f172a", fill="#ffffff"):
    s = f'<text x="{x}" y="{y+25}" text-anchor="middle" font-size="8.5" fill="#475569">{esc(sub)}</text>' if sub else ""
    return f'<circle cx="{x}" cy="{y}" r="14" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/><text x="{x}" y="{y+4}" text-anchor="middle" font-size="10" font-weight="bold" fill="{stroke}">{esc(lbl)}</text>' + s

def svg_lamp(x, y, code, fill_hex):
    return f'<circle cx="{x}" cy="{y}" r="13" fill="{fill_hex}" stroke="#0f172a" stroke-width="1.8"/><text x="{x}" y="{y+4}" text-anchor="middle" font-size="10" font-weight="bold" fill="#ffffff">{esc(code)}</text>'

def svg_th(x, y, idx, show_97=True):
    p = []
    if show_97:
        x97 = x - 24
        p.append(f'<line x1="{x97}" y1="{y-14}" x2="{x97}" y2="{y-5}" stroke="#0f172a" stroke-width="1.6"/><line x1="{x97}" y1="{y-3}" x2="{x97+5}" y2="{y+6}" stroke="#0f172a" stroke-width="1.6"/><line x1="{x97}" y1="{y+8}" x2="{x97}" y2="{y+16}" stroke="#0f172a" stroke-width="1.6"/><line x1="{x97+3}" y1="{y+1}" x2="{x-3}" y2="{y+1}" stroke="#0f172a" stroke-width="1.2" stroke-dasharray="3,2"/>')
    p.append(f'<line x1="{x}" y1="{y-14}" x2="{x}" y2="{y-5}" stroke="#0f172a" stroke-width="1.6"/><line x1="{x-4}" y1="{y-3}" x2="{x+1}" y2="{y+6}" stroke="#0f172a" stroke-width="1.6"/><line x1="{x}" y1="{y+8}" x2="{x}" y2="{y+16}" stroke="#0f172a" stroke-width="1.6"/><text x="{x+10}" y="{y+4}" font-size="8.5" font-weight="bold" fill="#c2410c" transform="rotate(-90 {x+10},{y+4})">TH-RY{idx}</text>')
    return "".join(p)

def generate_schematic_svg(cfg: dict, df: pd.DataFrame) -> str:
    zones = classify_bom_zones(df)
    fan_n = max(1, cfg["fan_total"]) if cfg["cooling_mode"] == "油泵冷卻 (OFWF)" else cfg["fan_total"]
    is_pump = (cfg["cooling_mode"] == "油泵冷卻 (OFWF)")
    need_th_97 = (cfg["has_sl_y"] or cfg["has_ol_alarm"])
    branches = []
    if cfg["has_phase_prot"]:
        branches.append(("PHASE", "47", "APR-4", "欠相保護"))
    for i in range(1, fan_n + 1):
        branches.append(("MOTOR", f"MS{i}", f"OP{i}" if is_pump else f"M{i}", f"油泵#{i}" if is_pump else f"風扇#{i}"))
    if cfg["has_oltc"]:
        branches.append(("SUB", "80L", "OLTC", "TO SH-06"))
    if cfg["has_oil_filter"]:
        branches.append(("SUB", "8F", "FILTER", "濾油機"))

    m_sp, lx0 = 82, 52
    left_end = max(210, lx0 + max(1, len(branches)) * m_sp)
    pt_x = left_end + 24
    ctrl_x0 = pt_x + (152 if cfg["need_pt"] else 78)
    rx = ctrl_x0 + 24
    x_cos = rx
    lamps, x_49x, x_47a = {}, None, None
    if fan_n > 0:
        rx += 205
        x_ms = rx
        ms_step = 82 if need_th_97 else 64
        rx += max(86, fan_n * ms_step + 22)
        if cfg["has_sl_y"]:
            lamps["Y"] = rx + 20; rx += 58
        if cfg["has_ol_alarm"]:
            x_49x = rx + 26; rx += 74
        if cfg["has_sl_r"]:
            lamps["R"] = rx + 20; rx += 58
        if cfg["has_sl_g"]:
            lamps["G"] = rx + 20; rx += 58
        x_tmr = rx if is_pump else None
        if is_pump:
            rx += 148
    else:
        x_ms = x_tmr = None
    if cfg["has_phase_prot"]:
        x_47a = rx + 28; rx += 78
    x_fl = rx if cfg["has_fl"] else None
    if cfg["has_fl"]:
        rx += 78
    x_ht = rx if cfg["has_heater"] else None
    if cfg["has_heater"]:
        rx += 88
    x_rtd = rx if cfg["has_rtd"] else None
    if cfg["has_rtd"]:
        rx += 108
    c_rungs = []
    for ci in zones["custom"]:
        c_rungs.append((rx + 36, ci)); rx += 82

    rail_end = rx + 20
    tw = max(1120, rail_end + 24)
    th = 560 + (50 if zones["custom"] else 0)
    yt, yx1, yb, ybus = 128, 176, 425, 185

    svg = [
        '<div style="background:#fff; padding:14px; border-radius:10px; border:1px solid #ddd; overflow-x:auto;">',
        f'<svg width="{tw}" height="{th}" xmlns="http://www.w3.org/2000/svg" style="font-family:-apple-system,sans-serif;">',
        f'<text x="18" y="24" font-size="15" font-weight="bold" fill="#0f172a">【控制迴路展開圖 SH-05】主迴路與保護控制接線圖（{esc(cfg["rev_tag"])}｜{esc(cfg["cooling_mode"])}）</text>',
        f'<text x="18" y="42" font-size="11.5" fill="#475569">主電源：{esc(cfg["main_power"])} ｜ 52M：{esc(cfg["m_brand"])} {esc(cfg["m_model"])} ({cfg["m_icu"]}kA) ｜ 控制電源：{esc(cfg["ac_ctrl"])}</text>',
        f'<rect x="14" y="54" width="{tw-28}" height="396" rx="6" fill="#fcfcfd" stroke="#334155" stroke-width="1.4" stroke-dasharray="8,4"/>',
        f'<line x1="{lx0}" y1="48" x2="{lx0}" y2="86" stroke="#0f172a" stroke-width="2.4"/><rect x="{lx0-24}" y="86" width="48" height="28" rx="3" fill="#eff6ff" stroke="#1d4ed8" stroke-width="2"/><text x="{lx0}" y="104" text-anchor="middle" font-size="11" font-weight="bold" fill="#1d4ed8">52M</text><line x1="{lx0}" y1="114" x2="{lx0}" y2="{ybus}" stroke="#0f172a" stroke-width="2.4"/>',
    ]
    if branches:
        last_bx = lx0 + (len(branches) - 1) * m_sp
        svg.append(f'<line x1="{lx0}" y1="{ybus}" x2="{last_bx}" y2="{ybus}" stroke="#dc2626" stroke-width="3"/>')
        for idx, (bk, bt, bc, bd) in enumerate(branches):
            bx = lx0 + idx * m_sp
            svg.append(f'<circle cx="{bx}" cy="{ybus}" r="3" fill="#dc2626"/><line x1="{bx}" y1="{ybus}" x2="{bx}" y2="215" stroke="#0f172a" stroke-width="1.8"/>')
            if bk == "PHASE":
                svg.append(f'<rect x="{bx-28}" y="215" width="56" height="46" rx="4" fill="#fef2f2" stroke="#dc2626" stroke-width="1.8"/><text x="{bx}" y="236" text-anchor="middle" font-size="10" font-weight="bold" fill="#b91c1c">47 (APR)</text><text x="{bx}" y="252" text-anchor="middle" font-size="8.2" fill="#dc2626">欠相保護</text>')
            elif bk == "MOTOR":
                svg.append(f'<rect x="{bx-22}" y="215" width="44" height="24" rx="3" fill="#ecfdf5" stroke="#059669" stroke-width="1.8"/><text x="{bx}" y="231" text-anchor="middle" font-size="10" font-weight="bold" fill="#047857">{esc(bt)}</text><line x1="{bx}" y1="239" x2="{bx}" y2="262" stroke="#0f172a" stroke-width="1.8"/><rect x="{bx-28}" y="262" width="56" height="24" rx="3" fill="#fff7ed" stroke="#ea580c" stroke-width="1.6"/><text x="{bx}" y="278" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#c2410c">TH {esc(cfg["th_label"])}</text><line x1="{bx}" y1="286" x2="{bx}" y2="474" stroke="#0f172a" stroke-width="1.8"/><circle cx="{bx}" cy="492" r="18" fill="#f8fafc" stroke="#0f172a" stroke-width="2"/><text x="{bx}" y="497" text-anchor="middle" font-size="12" font-weight="bold">{esc(bc)}</text><text x="{bx}" y="523" text-anchor="middle" font-size="9">{esc(bd)}</text>')
            else:
                svg.append(f'<rect x="{bx-24}" y="215" width="48" height="26" rx="3" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.8"/><text x="{bx}" y="232" text-anchor="middle" font-size="10" font-weight="bold" fill="#1d4ed8">{esc(bt)}</text><line x1="{bx}" y1="241" x2="{bx}" y2="305" stroke="#0f172a" stroke-width="1.8"/><rect x="{bx-30}" y="305" width="60" height="32" rx="4" fill="#f1f5f9" stroke="#334155"/><text x="{bx}" y="325" text-anchor="middle" font-size="9" font-weight="bold">{esc(bc)}</text>')

    svg.append(f'<line x1="{lx0}" y1="{yt}" x2="{ctrl_x0}" y2="{yt}" stroke="#0f172a" stroke-width="1.6"/><line x1="{lx0}" y1="{yt+30}" x2="{ctrl_x0-12}" y2="{yt+30}" stroke="#0f172a" stroke-width="1.6"/><line x1="{ctrl_x0-12}" y1="{yt+30}" x2="{ctrl_x0-12}" y2="{yb}" stroke="#0f172a" stroke-width="1.8"/><line x1="{ctrl_x0-12}" y1="{yb}" x2="{ctrl_x0}" y2="{yb}" stroke="#0f172a" stroke-width="1.8"/>')
    if cfg["need_pt"]:
        pc = pt_x + 64
        svg.append(f'<circle cx="{pc-7}" cy="{yt+15}" r="14" fill="#fff" stroke="#0284c7" stroke-width="1.8"/><circle cx="{pc+9}" cy="{yt+15}" r="14" fill="none" stroke="#0284c7" stroke-width="1.8"/><text x="{pc}" y="{yt-8}" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#0369a1">PT1 {esc(cfg["pt_model"])} ({cfg["pt_va"]}VA)</text>')

    svg.append(f'<line x1="{ctrl_x0}" y1="{yt}" x2="{rail_end}" y2="{yt}" stroke="#0f172a" stroke-width="2"/><line x1="{ctrl_x0}" y1="{yb}" x2="{rail_end}" y2="{yb}" stroke="#0f172a" stroke-width="2"/>')
    if fan_n > 0:
        xa, xm, xh = x_cos + 34, x_cos + 86, x_cos + 144
        svg.append(f'<line x1="{xa}" y1="{yt}" x2="{xa}" y2="237" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(xa, 251, "溫度計", ("11", "14"), "#0369a1") + f'<line x1="{xa}" y1="265" x2="{xa}" y2="334" stroke="#0f172a" stroke-width="1.6"/>')
        svg.append(f'<line x1="{xm}" y1="{yt}" x2="{xm}" y2="212" stroke="#0f172a" stroke-width="1.6"/>' + svg_nc(xm, 226, "OFF", ("", ""), "#b91c1c") + f'<line x1="{xm}" y1="240" x2="{xm}" y2="278" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(xm, 292, "ON", ("", ""), "#15803d") + f'<line x1="{xm}" y1="306" x2="{xm}" y2="364" stroke="#0f172a" stroke-width="1.6"/>' + svg_coil(xm, 378, "X1") + f'<line x1="{xm}" y1="392" x2="{xm}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
        svg.append(f'<line x1="{xm}" y1="260" x2="{xh}" y2="260" stroke="#0f172a" stroke-width="1.5"/><line x1="{xh}" y1="260" x2="{xh}" y2="278" stroke="#0f172a" stroke-width="1.5"/>' + svg_no(xh, 292, "X1", ("13", "14")) + f'<line x1="{xh}" y1="306" x2="{xh}" y2="334" stroke="#0f172a" stroke-width="1.5"/><line x1="{xa}" y1="334" x2="{xh}" y2="334" stroke="#0f172a" stroke-width="1.6"/>')

        m1x = x_ms + (34 if need_th_97 else 22)
        svg.append(f'<line x1="{m1x}" y1="{yt}" x2="{m1x}" y2="{yx1-14}" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(m1x, yx1, "X1", ("33", "34")))
        ymb = 242 if cfg["has_phase_prot"] else 236
        if cfg["has_phase_prot"]:
            svg.append(f'<line x1="{m1x}" y1="{yx1+14}" x2="{m1x}" y2="200" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(m1x, 214, "47", ("1", "3"), "#dc2626") + f'<line x1="{m1x}" y1="228" x2="{m1x}" y2="{ymb}" stroke="#0f172a" stroke-width="1.6"/>')
        else:
            svg.append(f'<line x1="{m1x}" y1="{yx1+14}" x2="{m1x}" y2="{ymb}" stroke="#0f172a" stroke-width="1.6"/>')
        if fan_n > 1:
            svg.append(f'<line x1="{m1x}" y1="{ymb}" x2="{m1x + (fan_n-1)*ms_step}" y2="{ymb}" stroke="#0f172a" stroke-width="1.8"/>')
        for i in range(1, fan_n + 1):
            mx = m1x + (i - 1) * ms_step
            svg.append(f'<line x1="{mx}" y1="{ymb}" x2="{mx}" y2="266" stroke="#0f172a" stroke-width="1.6"/>' + svg_coil(mx, 280, f"MS{i}", "", "#047857", "#ecfdf5") + f'<line x1="{mx}" y1="294" x2="{mx}" y2="362" stroke="#0f172a" stroke-width="1.6"/>' + svg_th(mx, 376, i, need_th_97) + f'<line x1="{mx}" y1="392" x2="{mx}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
            if need_th_97:
                svg.append(f'<line x1="{mx-24}" y1="392" x2="{mx-24}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/><line x1="{mx-24}" y1="338" x2="{mx-24}" y2="362" stroke="#0f172a" stroke-width="1.6"/>')
        end_th = x_49x or lamps.get("Y")
        if need_th_97 and end_th:
            svg.append(f'<line x1="{m1x-24}" y1="338" x2="{end_th}" y2="338" stroke="#0f172a" stroke-width="1.6"/>')
        if "Y" in lamps:
            lx = lamps["Y"]
            svg.append(f'<line x1="{lx}" y1="{yt}" x2="{lx}" y2="267" stroke="#0f172a" stroke-width="1.6"/>' + svg_lamp(lx, 280, "Y", "#eab308") + f'<line x1="{lx}" y1="293" x2="{lx}" y2="338" stroke="#0f172a" stroke-width="1.6"/>')
        if x_49x:
            svg.append(f'<line x1="{x_49x}" y1="{yt}" x2="{x_49x}" y2="266" stroke="#c2410c" stroke-width="1.6"/>' + svg_coil(x_49x, 280, "49X", "超載警報", "#c2410c", "#fff7ed") + f'<line x1="{x_49x}" y1="294" x2="{x_49x}" y2="338" stroke="#c2410c" stroke-width="1.6"/>')
        if "R" in lamps:
            lx = lamps["R"]
            svg.append(f'<line x1="{lx}" y1="{yt}" x2="{lx}" y2="{yx1-14}" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(lx, yx1, "", ("43", "44")) + f'<line x1="{lx}" y1="{yx1+14}" x2="{lx}" y2="267" stroke="#0f172a" stroke-width="1.6"/>' + svg_lamp(lx, 280, "R", "#ef4444") + f'<line x1="{lx}" y1="293" x2="{lx}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
        if "G" in lamps:
            lx = lamps["G"]
            svg.append(f'<line x1="{lx}" y1="{yt}" x2="{lx}" y2="{yx1-14}" stroke="#0f172a" stroke-width="1.6"/>' + svg_nc(lx, yx1, "", ("21", "22")) + f'<line x1="{lx}" y1="{yx1+14}" x2="{lx}" y2="267" stroke="#0f172a" stroke-width="1.6"/>' + svg_lamp(lx, 280, "G", "#22c55e") + f'<line x1="{lx}" y1="293" x2="{lx}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
        if x_tmr:
            t1, t2 = x_tmr + 22, x_tmr + 88
            svg.append(f'<line x1="{t1}" y1="{yt}" x2="{t1}" y2="299" stroke="#0f172a" stroke-width="1.6"/>' + svg_coil(t1, 313, "T1", "10s延時", "#7c3aed", "#f5f3ff") + f'<line x1="{t1}" y1="327" x2="{t1}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
            svg.append(f'<line x1="{t2}" y1="{yt}" x2="{t2}" y2="292" stroke="#0f172a" stroke-width="1.6"/><rect x="{t2-26}" y="292" width="52" height="36" rx="4" fill="#fef2f2" stroke="#b91c1c"/><text x="{t2}" y="314" text-anchor="middle" font-size="8.5" fill="#991b1b">OF1/WF1</text><line x1="{t2}" y1="328" x2="{t2}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
    if x_47a:
        svg.append(f'<line x1="{x_47a}" y1="{yt}" x2="{x_47a}" y2="180" stroke="#dc2626" stroke-width="1.6"/>' + svg_nc(x_47a, 194, "47", ("1", "4"), "#dc2626") + f'<line x1="{x_47a}" y1="208" x2="{x_47a}" y2="292" stroke="#dc2626" stroke-width="1.6"/><rect x="{x_47a-26}" y="292" width="52" height="36" rx="4" fill="#fef2f2" stroke="#dc2626"/><text x="{x_47a}" y="314" text-anchor="middle" font-size="8.5" fill="#b91c1c">欠相警報</text><line x1="{x_47a}" y1="328" x2="{x_47a}" y2="{yb}" stroke="#dc2626" stroke-width="1.6"/>')
    if x_fl:
        fx = x_fl + 22
        svg.append(f'<line x1="{fx}" y1="{yt}" x2="{fx}" y2="298" stroke="#0f172a" stroke-width="1.6"/><rect x="{fx-22}" y="298" width="44" height="28" rx="4" fill="#fefce8" stroke="#ca8a04"/><text x="{fx}" y="316" text-anchor="middle" font-size="9" font-weight="bold" fill="#854d0e">FL LED</text><line x1="{fx}" y1="326" x2="{fx}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
    if x_ht:
        hx = x_ht + 26
        svg.append(f'<line x1="{hx}" y1="{yt}" x2="{hx}" y2="216" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(hx, 230, "HC", ("1", "2"), "#0284c7") + f'<line x1="{hx}" y1="244" x2="{hx}" y2="296" stroke="#0f172a" stroke-width="1.6"/><rect x="{hx-26}" y="296" width="52" height="30" rx="4" fill="#fff7ed" stroke="#ea580c"/><text x="{hx}" y="315" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#c2410c">HEATER</text><line x1="{hx}" y1="326" x2="{hx}" y2="{yb}" stroke="#0f172a" stroke-width="1.6"/>')
    if x_rtd:
        rxt = x_rtd + 44
        svg.append(f'<line x1="{rxt}" y1="{yt}" x2="{rxt}" y2="240" stroke="#0d9488" stroke-width="1.6"/><rect x="{rxt-36}" y="240" width="72" height="50" rx="5" fill="#f0fdfa" stroke="#0d9488" stroke-width="1.6"/><text x="{rxt}" y="268" text-anchor="middle" font-size="9" font-weight="bold" fill="#0f766e">T-TRD×{cfg["rtd_ch"]}</text><line x1="{rxt}" y1="290" x2="{rxt}" y2="{yb}" stroke="#0d9488" stroke-width="1.6"/>')
    for ccx, ci in c_rungs:
        svg.append(f'<line x1="{ccx}" y1="{yt}" x2="{ccx}" y2="265" stroke="#d97706" stroke-width="1.6"/><rect x="{ccx-28}" y="265" width="56" height="46" rx="5" fill="#fef3c7" stroke="#d97706" stroke-width="1.6"/><text x="{ccx}" y="292" text-anchor="middle" font-size="9" font-weight="bold" fill="#92400e">{esc(ci["tag"][:8])}</text><line x1="{ccx}" y1="311" x2="{ccx}" y2="{yb}" stroke="#d97706" stroke-width="1.6"/>')

    tb_parts = [f"{t['tag']}({t['model']} ×{t['qty']}{'組' if '整組式' in t['spec'] else 'P'})" for t in zones["terminals"] if "橋接桿" not in t["name"]]
    svg.append(f'<text x="{ctrl_x0}" y="476" font-size="10" fill="#5b21b6">端子台配置（詳見 SH-08）：{esc("、".join(tb_parts))}</text>')
    svg.append('</svg></div>')
    return "\n".join(svg)

def generate_panel_layout_svg(cfg: dict, df: pd.DataFrame) -> str:
    zones = classify_bom_zones(df)
    svg = [
        '<div style="background:#fff; padding:14px; border-radius:10px; border:1px solid #ddd; overflow-x:auto;">',
        '<svg width="1000" height="530" xmlns="http://www.w3.org/2000/svg" style="font-family:-apple-system,sans-serif;">',
        f'<text x="20" y="26" font-size="15" font-weight="bold" fill="#1e293b">【實體配置圖 SH-04】門板與盤內裝置板配置示意（{esc(cfg["rev_tag"])}）</text>',
        '<rect x="24" y="54" width="330" height="450" rx="6" fill="#f1f5f9" stroke="#334155" stroke-width="2.5"/>',
        '<text x="189" y="80" text-anchor="middle" font-size="12" font-weight="bold">外門板 (FRONT DOOR)</text>',
        '<rect x="380" y="54" width="596" height="450" rx="6" fill="#fffdf7" stroke="#334155" stroke-width="2.5"/>',
        '<text x="678" y="80" text-anchor="middle" font-size="12" font-weight="bold">盤內裝置板 (MOUNTING PLATE)</text>',
    ]
    # 門板元件
    dy_c = 105
    for item in zones["door_panel"]:
        svg.append(f'<rect x="44" y="{dy_c}" width="290" height="34" rx="4" fill="#fff" stroke="#475569"/><text x="56" y="{dy_c+21}" font-size="10.5" font-weight="bold" fill="#0f172a">{esc(item["tag"])} | {esc(item["name"])} ({esc(item["model"])} ×{item["qty"]})</text>')
        dy_c += 42
        if dy_c > 460:
            break
    # 盤內三層
    cx = 400
    for item in zones["power_mccb"]:
        bw = 95
        if cx + bw > 960:
            break
        svg.append(f'<rect x="{cx}" y="105" width="{bw}" height="82" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/><text x="{cx+bw/2}" y="138" text-anchor="middle" font-size="11" font-weight="bold" fill="#1d4ed8">{esc(item["tag"])}</text><text x="{cx+bw/2}" y="158" text-anchor="middle" font-size="9">{esc(item["model"][:11])}</text>')
        cx += bw + 10
    mid = []
    for item in zones["internal_ctrl"]:
        if item["tag"] in ("HEATER", "FL", "DOOR-SW") or "C-FUSE 座" in item["name"]:
            continue
        if item["tag"].startswith("MS"):
            for k in range(1, item["qty"] + 1):
                mid.append((f"MS{k}", item["model"][:10], "#ecfdf5", "#059669"))
        else:
            q_s = f"×{item['qty']}" if item["qty"] > 1 else ""
            mid.append((f"{item['tag']}{q_s}", item["model"][:10], "#f8fafc", "#334155"))
    for ci in zones["custom"]:
        mid.append((f"★{ci['tag']}", ci["model"][:10], "#fef3c7", "#b45309"))
    for idx, (tl, ml, bg, bd) in enumerate(mid[:14]):
        rr, cc = divmod(idx, 7)
        bx, by = 400 + cc * 80, 215 + rr * 56
        svg.append(f'<rect x="{bx}" y="{by}" width="74" height="46" rx="4" fill="{bg}" stroke="{bd}"/><text x="{bx+37}" y="{by+19}" text-anchor="middle" font-size="9.5" font-weight="bold" fill="{bd}">{esc(tl[:9])}</text><text x="{bx+37}" y="{by+36}" text-anchor="middle" font-size="8.2" fill="#475569">{esc(ml[:9])}</text>')
    tx = 400
    for item in zones["terminals"]:
        if "橋接桿" in item["name"]:
            continue
        unit = "組" if "整組式" in item["spec"] else "P"
        svg.append(f'<rect x="{tx}" y="380" width="168" height="72" rx="4" fill="#f3e8ff" stroke="#6d28d9" stroke-width="1.6"/><text x="{tx+84}" y="408" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#4c1d95">{esc(item["tag"])} ({esc(item["model"])})</text><text x="{tx+84}" y="430" text-anchor="middle" font-size="9.5" fill="#5b21b6">數量：{item["qty"]} {unit}</text>')
        tx += 178
    svg.append('</svg></div>')
    return "\n".join(svg)

def generate_oltc_svg(cfg: dict) -> str:
    if not cfg["has_oltc"]:
        return '<div style="background:#fff; padding:24px; border-radius:10px; border:1px solid #ddd; text-align:center;"><p style="font-size:15px; font-weight:bold; color:#475569;">⚙️ 目前未啟用「OLTC 分接頭切換控制迴路 (SH-06)」</p></div>'
    return f'''<div style="background:#fff; padding:14px; border-radius:10px; border:1px solid #ddd; overflow-x:auto;">
    <svg width="920" height="360" xmlns="http://www.w3.org/2000/svg" style="font-family:-apple-system,sans-serif;">
    <text x="18" y="24" font-size="15" font-weight="bold" fill="#0f172a">【OLTC 控制迴路展開圖 SH-06】有載分接頭切換與保護迴路（{esc(cfg["rev_tag"])}）</text>
    <line x1="40" y1="90" x2="880" y2="90" stroke="#0f172a" stroke-width="2"/><line x1="40" y1="310" x2="880" y2="310" stroke="#0f172a" stroke-width="2"/>
    <rect x="70" y="130" width="90" height="44" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.8"/><text x="115" y="156" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#1d4ed8">80L (3P)</text>
    <line x1="250" y1="90" x2="250" y2="186" stroke="#0f172a" stroke-width="1.6"/>{svg_coil(250, 200, "27PT", "欠壓監測", "#0369a1", "#e0f2fe")}<line x1="250" y1="214" x2="250" y2="310" stroke="#0f172a" stroke-width="1.6"/>
    <line x1="420" y1="90" x2="420" y2="160" stroke="#0f172a" stroke-width="1.6"/><rect x="380" y="160" width="80" height="28" rx="4" fill="#f8fafc" stroke="#334155"/><text x="420" y="178" text-anchor="middle" font-size="9.5" font-weight="bold">43R (L/R)</text>
    <line x1="420" y1="188" x2="420" y2="250" stroke="#0f172a" stroke-width="1.6"/><rect x="380" y="250" width="80" height="30" rx="4" fill="#ecfdf5" stroke="#059669"/><text x="420" y="269" text-anchor="middle" font-size="9" font-weight="bold" fill="#047857">7-24LR 升/降</text><line x1="420" y1="280" x2="420" y2="310" stroke="#0f172a" stroke-width="1.6"/>
    <line x1="620" y1="90" x2="620" y2="186" stroke="#0f172a" stroke-width="1.6"/>{svg_coil(620, 200, "48T", "逾時保護", "#7c3aed", "#f5f3ff")}<line x1="620" y1="214" x2="620" y2="310" stroke="#0f172a" stroke-width="1.6"/>
    <line x1="770" y1="90" x2="770" y2="240" stroke="#dc2626" stroke-width="1.6"/><rect x="724" y="240" width="92" height="38" rx="4" fill="#fef2f2" stroke="#dc2626"/><text x="770" y="263" text-anchor="middle" font-size="9" font-weight="bold" fill="#b91c1c">逾時警報 SH-07</text><line x1="770" y1="278" x2="770" y2="310" stroke="#dc2626" stroke-width="1.6"/>
    </svg></div>'''

def generate_alarm_svg(cfg: dict) -> str:
    pts = st.session_state.get("w_alarm_points", 0)
    is_dc = (cfg["dc_ctrl"] != "無")
    if pts == 0 and not is_dc:
        return '<div style="background:#fff; padding:24px; border-radius:10px; border:1px solid #ddd; text-align:center;"><p style="font-size:15px; font-weight:bold; color:#475569;">🚨 目前未配置故障指示器與獨立警報迴路</p></div>'
    chs = []
    if cfg["has_ol_alarm"]:
        chs.append(("30-1", "49X 超載"))
    if cfg["has_phase_prot"]:
        chs.append((f"30-{len(chs)+1}", "47 欠相"))
    for nm in ["油溫高 26O", "繞組溫高 26W", "油位 33Q", "釋壓閥 63P"]:
        if len(chs) < max(4, min(pts, 6)):
            chs.append((f"30-{len(chs)+1}", nm))
    if pts > len(chs):
        chs.append((f"30-{len(chs)+1}~{pts}", "預留警報"))
    w = max(920, 220 + len(chs) * 105 + 160)
    svg = [
        '<div style="background:#fff; padding:14px; border-radius:10px; border:1px solid #ddd; overflow-x:auto;">',
        f'<svg width="{w}" height="380" xmlns="http://www.w3.org/2000/svg" style="font-family:-apple-system,sans-serif;">',
        f'<text x="18" y="24" font-size="15" font-weight="bold" fill="#0f172a">【警報與故障指示器迴路圖 SH-07】不二 TKL 120 × {pts} 點（電源：{esc(cfg["dc_ctrl"] if is_dc else cfg["ac_ctrl"])}）</text>',
        f'<line x1="36" y1="90" x2="{w-36}" y2="90" stroke="#0f172a" stroke-width="2"/><line x1="36" y1="320" x2="{w-36}" y2="320" stroke="#0f172a" stroke-width="2"/>',
    ]
    cx = 130
    for tag, desc in chs:
        svg.append(f'<line x1="{cx}" y1="90" x2="{cx}" y2="146" stroke="#0f172a" stroke-width="1.6"/>' + svg_no(cx, 160, "", ("", ""), "#334155") + f'<text x="{cx}" y="138" text-anchor="middle" font-size="8.5" font-weight="bold">{esc(desc)}</text><line x1="{cx}" y1="174" x2="{cx}" y2="230" stroke="#0f172a" stroke-width="1.6"/><rect x="{cx-32}" y="230" width="64" height="42" rx="4" fill="#fffbeb" stroke="#d97706" stroke-width="1.6"/><text x="{cx}" y="255" text-anchor="middle" font-size="10" font-weight="bold" fill="#92400e">{esc(tag)}</text><line x1="{cx}" y1="272" x2="{cx}" y2="320" stroke="#0f172a" stroke-width="1.6"/>')
        cx += 105
    bz_lbl = "BZ2 (DC)" if is_dc else "BZ1 (AC)"
    svg.append(f'<line x1="{cx+20}" y1="90" x2="{cx+20}" y2="230" stroke="#7c3aed" stroke-width="1.6"/><rect x="{cx-12}" y="230" width="64" height="42" rx="6" fill="#fef2f2" stroke="#dc2626" stroke-width="1.8"/><text x="{cx+20}" y="255" text-anchor="middle" font-size="10" font-weight="bold" fill="#b91c1c">{bz_lbl}</text><line x1="{cx+20}" y1="272" x2="{cx+20}" y2="320" stroke="#7c3aed" stroke-width="1.6"/>')
    svg.append('</svg></div>')
    return "\n".join(svg)

def generate_terminal_svg(cfg: dict, tb_df: pd.DataFrame) -> str:
    tb1 = tb_df[tb_df["端子台"] == "TB1"].reset_index(drop=True)
    bct = tb_df[tb_df["端子台"] != "TB1"].reset_index(drop=True)
    row_h = 26
    h = 92 + max(len(tb1), len(bct), 6) * row_h + 24
    svg = [
        '<div style="background:#fff; padding:14px; border-radius:10px; border:1px solid #ddd; overflow-x:auto; max-height:600px; overflow-y:auto;">',
        f'<svg width="1120" height="{h}" xmlns="http://www.w3.org/2000/svg" style="font-family:-apple-system,sans-serif;">',
        f'<text x="18" y="24" font-size="15" font-weight="bold" fill="#0f172a">【端子台接續圖 SH-08】逐 P 編號、盤內接點與盤外去向總圖（{esc(cfg["rev_tag"])}）</text>',
        f'<text x="18" y="42" font-size="11.5" fill="#475569">TB1（共 {len(tb1)} P） ｜ BCT 短路端子台（共 {len(bct)} P）</text>',
    ]
    def draw_strip(df_s, x0, title, bg, bd):
        svg.append(f'<text x="{x0}" y="68" font-size="11.5" font-weight="bold" fill="{bd}">■ {esc(title)}</text>')
        for i, r in df_s.iterrows():
            y = 86 + i * row_h
            fb = "#f8fafc" if "SPARE" in str(r["備註"]) else bg
            svg.append(f'<line x1="{x0+150}" y1="{y+13}" x2="{x0+165}" y2="{y+13}" stroke="#334155"/><line x1="{x0+255}" y1="{y+13}" x2="{x0+270}" y2="{y+13}" stroke="#334155"/><rect x="{x0+165}" y="{y+2}" width="90" height="22" rx="2" fill="{fb}" stroke="{bd}"/><text x="{x0+210}" y="{y+16}" text-anchor="middle" font-size="8.8" font-weight="bold">{esc(r["編號(P)"])} | {esc(r["線號"])}</text><text x="{x0+146}" y="{y+16}" text-anchor="end" font-size="8.8" fill="#334155">{esc(str(r["盤內接點"])[:18])}</text><text x="{x0+274}" y="{y+16}" font-size="8.8" fill="#0f172a">{esc(str(r["盤外/現場去向"])[:28])}</text>')
    draw_strip(tb1, 18, f"TB1 控制與動力端子台 ({len(tb1)}P)", "#f3e8ff", "#6d28d9")
    if len(bct) > 0:
        draw_strip(bct, 585, f"{bct.iloc[0]['端子台']} ({len(bct)}P)", "#e0f2fe", "#0369a1")
    svg.append('</svg></div>')
    return "\n".join(svg)

# =========================================================
# 4. 視圖 6：互動式 3D 立體盤面與深度干涉檢查
# =========================================================
def _parse_dim_mm(dim_str: str, fallback=(50.0, 80.0, 70.0)):
    nums = re.findall(r"\d+(?:\.\d+)?", str(dim_str))
    return (float(nums[0]), float(nums[1]), float(nums[2])) if len(nums) >= 3 else fallback

def _make_box_mesh(x0, y0, z0, x1, y1, z1, color, name, hover, opacity=0.92):
    return go.Mesh3d(
        x=[x0, x1, x1, x0, x0, x1, x1, x0], y=[y0, y0, y1, y1, y0, y0, y1, y1], z=[z0, z0, z0, z0, z1, z1, z1, z1],
        i=[7, 0, 0, 0, 4, 4, 6, 6, 4, 0, 3, 2], j=[3, 4, 1, 2, 5, 6, 5, 2, 0, 1, 6, 3], k=[0, 7, 2, 3, 6, 7, 1, 1, 5, 5, 7, 6],
        color=color, opacity=opacity, name=name, hoverinfo="text", text=hover, flatshading=True, showscale=False,
    )

def _make_wireframe(x0, y0, z0, x1, y1, z1):
    edges = [([x0, x1], [y0, y0], [z0, z0]), ([x1, x1], [y0, y1], [z0, z0]), ([x1, x0], [y1, y1], [z0, z0]), ([x0, x0], [y1, y0], [z0, z0]), ([x0, x1], [y0, y0], [z1, z1]), ([x1, x1], [y0, y1], [z1, z1]), ([x1, x0], [y1, y1], [z1, z1]), ([x0, x0], [y1, y0], [z1, z1]), ([x0, x0], [y0, y0], [z0, z1]), ([x1, x1], [y0, y0], [z0, z1]), ([x1, x1], [y1, y1], [z0, z1]), ([x0, x0], [y1, y1], [z0, z1])]
    xs, ys, zs = [], [], []
    for ex, ey, ez in edges:
        xs.extend(ex + [None]); ys.extend(ey + [None]); zs.extend(ez + [None])
    return go.Scatter3d(x=xs, y=ys, z=zs, mode="lines", line=dict(color="#1e293b", width=4), hoverinfo="skip", showlegend=False)

def render_3d_panel_tab(cfg: dict, df: pd.DataFrame):
    st.markdown("#### 🧊 互動式 3D 立體盤面與深度干涉檢查（數位分身預覽）")
    if not HAS_PLOTLY:
        st.error("❌ 尚未安裝 `plotly` 套件，請執行 `pip install plotly` 後重整。")
        return
    c1, c2, c3, c4 = st.columns([1, 1, 1, 1.2])
    with c1:
        box_w = st.number_input("箱體寬度 W (mm)", 400, 1200, 600, 50, key="d3_w")
    with c2:
        box_h = st.number_input("箱體高度 H (mm)", 500, 1400, 800, 50, key="d3_h")
    with c3:
        box_d = st.number_input("箱體深度 D (mm)", 150, 450, 250, 25, key="d3_d")
    with c4:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        show_door = st.checkbox("顯示外門板與門後凸出深度", value=True, key="d3_door")

    plate_y, usable_w = 25.0, box_w - 90.0
    r1, r2, r3, door = [], [], [], []
    for _, r in df.iterrows():
        nm, tg, md, q, ds = str(r["名稱"]), str(r["代號"]), str(r["型式"]), int(r["數量"]), str(r["尺寸 W×H×D(mm)"])
        if "橋接桿" in nm or "C-FUSE 座" in nm:
            continue
        if any(k in nm for k in ["指示燈", "按鈕", "切換開關", "故障指示器"]):
            w, h, d = _parse_dim_mm(ds, (40.0, 40.0, 60.0))
            door.append((tg, nm, md, w, h, d if "故障指示器" in nm else max(35.0, d - 15.0), q))
        elif any(k in nm for k in ["無熔絲斷路器", "比壓器"]):
            w, h, d = _parse_dim_mm(ds, (75.0, 130.0, 70.0))
            r1.append((tg, nm, md, w, h, d, "#0284c7" if "比壓器" in nm else "#2563eb"))
        elif "端子台" in nm or tg.startswith("TB"):
            w, h, d = _parse_dim_mm(ds, (8.2, 50.0, 65.0))
            is_set = "整組式" in str(r["規格（依據公開型錄）"])
            tw, h, d = (135.0 * q, 55.0, 50.0) if is_set else (w * q, h, d)
            r3.append((f"{tg} ({q}{'組' if is_set else 'P'})", nm, md, tw, h, d, "#7c3aed"))
        elif tg == "HEATER":
            w, h, d = _parse_dim_mm(ds, (35.3, 158.0, 64.0))
            r3.append((tg, nm, md, w, h, d, "#ea580c"))
        elif tg in ("FL", "DOOR-SW"):
            continue
        else:
            w, h, d = _parse_dim_mm(ds, (45.0, 80.0, 80.0))
            if tg.startswith("MS"):
                for i in range(1, q + 1):
                    r2.append((f"MS{i}", nm, md, w, h, d, "#059669"))
            else:
                col = "#dc2626" if (tg.startswith("47") or tg == "49X") else ("#d97706" if nm.startswith("【客製追加】") else "#475569")
                r2.append((tg, nm, md, w, h, d, col))

    max_int = max([x[5] for x in (r1 + r2 + r3)], default=0.0)
    max_dr = max([x[5] for x in door], default=0.0)
    clr = (box_d - max_dr) - (plate_y + max_int)
    w1, w2, w3 = sum(x[3] + 10 for x in r1), sum(x[3] + 6 for x in r2), sum(x[3] + 12 for x in r3)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("箱體外尺寸", f"{box_w}×{box_h}×{box_d} mm")
    k2.metric("盤內最深元件", f"{plate_y + max_int:.0f} mm")
    k3.metric("門後最深凸出", f"{max_dr:.0f} mm")
    k4.metric("前後最小淨空", f"{clr:.0f} mm", delta="深度干涉！" if clr < 0 else ("偏緊" if clr < 25 else "安全"), delta_color="inverse" if clr < 25 else "normal")
    if clr < 0:
        st.error(f"🚨 **嚴重深度干涉（箱門無法關閉）**：請將箱體深度加大至至少 **{int(plate_y + max_int + max_dr + 30)} mm**！")
    elif clr < 25:
        st.warning(f"⚠️ 深度淨空僅剩 {clr:.0f} mm，建議保留 30mm 以上線束空間。")
    else:
        st.success(f"✅ 前後深度檢查通過，保留 **{clr:.0f} mm** 安全淨空。")
    for rn, rw in [("第 1 層", w1), ("第 2 層", w2), ("第 3 層", w3)]:
        if rw > usable_w:
            st.warning(f"⚠️ `{rn}` 總寬度約 {rw:.0f} mm，超過可用底板寬度 {usable_w:.0f} mm。")

    traces = [_make_wireframe(0, 0, 0, box_w, box_d, box_h), _make_box_mesh(20, 15, 25, box_w - 20, plate_y, box_h - 25, "#e2e8f0", "裝置底板", "盤內裝置底板", 0.45)]
    for lst, zc, gp in [(r1, box_h * 0.78, 10.0), (r2, box_h * 0.48, 6.0), (r3, box_h * 0.18, 12.0)]:
        cx = 45.0
        for tg, nm, md, w, h, d, col in lst:
            hit = (plate_y + d) > (box_d - max_dr) and show_door
            traces.append(_make_box_mesh(cx, plate_y, zc - h/2, cx + w, plate_y + d, zc + h/2, "#ef4444" if hit else col, tg, f"<b>{tg}</b> ({md})<br>尺寸: {w:.0f}×{h:.0f}×{d:.0f} mm"))
            cx += w + gp
    if show_door:
        traces.append(_make_box_mesh(0, box_d - 3, 0, box_w, box_d, box_h, "#94a3b8", "外門板", "前門板 (半透明)", 0.12))
        dx = 70.0
        for tg, nm, md, w, h, bd, q in door:
            if "故障指示器" in nm:
                fw, fh = min(q, 6) * w, max(1, (q + 5) // 6) * h
                fx0, fz0 = (box_w - fw) / 2, box_h * 0.18
                traces.append(_make_box_mesh(fx0, box_d - bd, fz0, fx0 + fw, box_d - 3, fz0 + fh, "#ef4444" if (box_d - bd) < (plate_y + max_int) else "#f59e0b", tg, f"<b>{tg}</b> ({md}×{q})<br>背深: {bd:.0f}mm", 0.75))
            else:
                traces.append(_make_box_mesh(dx, box_d - bd, box_h * 0.68, dx + w, box_d - 3, box_h * 0.68 + h, "#0ea5e9", tg, f"<b>{tg}</b> ({md})<br>背深: {bd:.0f}mm", 0.72))
                dx += w + 35.0
    fig = go.Figure(data=traces)
    fig.update_layout(height=580, margin=dict(l=0, r=0, t=10, b=0), scene=dict(xaxis=dict(title="寬 X (mm)", range=[-20, max(box_w + 40, w1 + 60, w2 + 60, w3 + 60)]), yaxis=dict(title="深 Y (mm)", range=[-20, box_d + 40]), zaxis=dict(title="高 Z (mm)", range=[-20, box_h + 40]), aspectmode="data", camera=dict(eye=dict(x=1.45, y=1.55, z=0.85))), showlegend=False)
    st.plotly_chart(fig, use_container_width=True)

# =========================================================
# 5. AutoCAD DXF 匯出與解析
# =========================================================
def generate_dxf_bytes(cfg: dict, df: pd.DataFrame, tb_df: pd.DataFrame, inject_error: bool = False) -> bytes:
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for ln, col in [("SCHEMATIC", 7), ("SH08_TERMINAL", 6), ("BOM_TABLE", 3), ("TITLE_BLOCK", 5), ("TERMINAL_NOTE", 6)]:
        doc.layers.add(ln, color=col)
    msp.add_lwpolyline([(0, 0), (841, 0), (841, 420), (0, 420), (0, 0)], dxfattribs={"layer": "TITLE_BLOCK"})
    msp.add_text("TITLE: TRANSFORMER CONTROL BOX (SH-04 ~ SH-08)", dxfattribs={"layer": "TITLE_BLOCK", "height": 3.5}).set_placement((586, 30))
    msp.add_text(f"REV: {cfg['rev_tag']}", dxfattribs={"layer": "TITLE_BLOCK", "height": 4.2}).set_placement((586, 6))
    tb_v = "AC 220V" if (inject_error and cfg["main_power"] != "AC 220V") else cfg["main_power"]
    msp.add_text(f"TB_SOURCE_VOLTAGE={tb_v}", dxfattribs={"layer": "TERMINAL_NOTE", "height": 2.8}).set_placement((15, 12))
    msp.add_text(f"SCH_MAIN_VOLTAGE={cfg['main_power']}", dxfattribs={"layer": "SCHEMATIC", "height": 2.6}).set_placement((42, 370))
    if cfg["need_pt"]:
        pt_v = f"{cfg['main_power']}/AC 110V" if (inject_error and cfg["ac_ctrl"] == "AC 220V") else f"{cfg['main_power']}/{cfg['ac_ctrl']}"
        msp.add_text(f"SCH_PT1={pt_v}", dxfattribs={"layer": "SCHEMATIC", "height": 2.4}).set_placement((42, 355))
    sch_fans = cfg["fan_total"] + (1 if (inject_error and not cfg["need_pt"] and cfg["main_power"] == "AC 220V") else 0)
    for i in range(1, sch_fans + 1):
        msp.add_text(f"SCH_FAN{i}=FLA_{cfg['fan_fla']}A|TH_{cfg['th_label']}", dxfattribs={"layer": "SCHEMATIC", "height": 2.2}).set_placement((42, 340 - i * 12))
    by = 400
    for _, r in df.iterrows():
        msp.add_text(f"BOM|{r['代號']}|{r['型式']}|QTY={r['數量']}|{r['規格（依據公開型錄）']}", dxfattribs={"layer": "BOM_TABLE", "height": 2.1}).set_placement((568, by))
        by -= 6.5
    ty = 405
    for _, r in tb_df.iterrows():
        msp.add_text(f"{r['編號(P)']} | {r['線號']} | IN:{r['盤內接點']} -> OUT:{r['盤外/現場去向']}", dxfattribs={"layer": "SH08_TERMINAL", "height": 2.0}).set_placement((860, ty))
        ty -= 4.5
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode("utf-8")

def parse_dxf_info(uploaded_file):
    doc = ezdxf.read(io.StringIO(uploaded_file.getvalue().decode("utf-8", errors="ignore")))
    rev, sch, bom, fans, tbn = "未標示", {}, {}, [], {}
    for e in doc.modelspace().query("TEXT"):
        ly, tx = e.dxf.layer, e.dxf.text.strip()
        if ly == "TITLE_BLOCK" and tx.startswith("REV:"):
            rev = tx.replace("REV:", "").strip()
        elif ly == "TERMINAL_NOTE" and "=" in tx:
            k, v = tx.split("=", 1); tbn[k.strip()] = v.strip()
        elif ly == "SCHEMATIC":
            if tx.startswith("SCH_FAN"):
                fans.append(tx)
            if "=" in tx:
                k, v = tx.split("=", 1); sch[k.strip()] = v.strip()
        elif ly == "BOM_TABLE" and tx.startswith("BOM|"):
            ps = tx.split("|")
            if len(ps) >= 5:
                qm = re.search(r"QTY=(\d+)", ps[3])
                bom[ps[1].strip()] = {"model": ps[2].strip(), "qty": int(qm.group(1)) if qm else 0, "spec": ps[4].strip()}
    return {"rev": rev, "sch_items": sch, "sch_fan_count": len(fans), "bom_items": bom, "tb_note": tbn}

# =========================================================
# 6. 核心計算與輸出整合
# =========================================================
def build_project_outputs():
    mp, icu, acc, dcc = st.session_state["w_main_power"], st.session_state["w_req_icu"], st.session_state["w_ac_ctrl"], st.session_state["w_dc_ctrl"]
    cm, ft, fla, msb = st.session_state["w_cooling_mode"], st.session_state["w_fan_total"], st.session_state["w_fan_fla"], st.session_state["w_ms_brand"]
    bs, bp, oltc, oilf, htr = st.session_state["w_bct_sets"], st.session_state["w_bct_poles"], st.session_state["w_has_oltc"], st.session_state["w_has_oil_filter"], st.session_state["w_has_heater"]
    rtd, rch, ola, ph = st.session_state["w_has_rtd"], st.session_state["w_rtd_ch"], st.session_state["w_has_ol_alarm"], st.session_state["w_has_phase_prot"]
    ap, tbb, rev, ierr = st.session_state["w_alarm_points"], st.session_state["w_tb_brand"], st.session_state["w_rev_tag"], st.session_state["w_inject_err"]
    slr, slg, sly, fl, dsw = st.session_state["w_has_sl_r"], st.session_state["w_has_sl_g"], st.session_state["w_has_sl_y"], st.session_state["w_has_fl"], st.session_state["w_has_door_sw"]

    need_pt = (mp != acc)
    use_m = (msb == "三菱電機 (MS-T系列)")
    h_va, in_va, ms_info = 0.0, 0.0, None
    if ft > 0:
        ms_info = pick_magnetic_switch(msb, fla, mp, acc)
        h_va += ms_info[4] * ft + (7.0 if use_m else 12.0) + ((7.0 if use_m else 12.0) if ola else 0) + (3.0 if cm == "油泵冷卻 (OFWF)" else 0)
        in_va = max(in_va, ms_info[5])
    if oltc:
        h_va += 15.0
    if rtd and rch > 0:
        h_va += rch * 5.0
    if htr:
        h_va += 100.0
    if fl:
        h_va += 10.0

    pt_req = max(500.0 if (mp == "AC 480V" or oltc) else 100.0, (h_va + in_va) * 1.15)
    pt = pick_pt(pt_req)
    mb, mm, maf, micu, mdim, mmto, mdays = pick_mccb(mp, icu, 3)

    cfg = {"main_power": mp, "ac_ctrl": acc, "dc_ctrl": dcc, "cooling_mode": cm, "need_pt": need_pt, "pt_va": pt["va"], "pt_model": pt["model"], "fan_total": ft, "fan_fla": fla, "m_brand": mb, "m_model": mm, "m_af": maf, "m_icu": micu, "ms_model": ms_info[1] if ms_info else "-", "th_label": ms_info[2] if ms_info else "-", "has_oltc": oltc, "has_oil_filter": oilf, "has_heater": htr, "has_rtd": rtd, "rtd_ch": rch, "has_ol_alarm": ola, "has_phase_prot": ph, "has_sl_r": slr, "has_sl_g": slg, "has_sl_y": sly, "has_fl": fl, "has_door_sw": dsw, "rev_tag": rev, "total_hold_va": h_va, "max_inrush_va": in_va, "mto_warnings": []}
    tb_df, tb1_q, bct_q = build_terminal_schedule(cfg, st.session_state["custom_items"], bs, bp, ap, tbb)

    items, warns = [], []
    items.append(["無熔絲斷路器", "52M", mb, mm, f"3P {maf}AF 20AT {micu}kA at {mp} ({mmto})", 1, mdim, mdays])
    if "訂貨式" in mmto:
        warns.append(f"`52M ({mb} {mm})` 屬訂貨式／進口機種（約 {mdays} 天）。")
    if ft > 0 and mp in ("AC 440V", "AC 480V"):
        items.append(["無熔絲斷路器", "52F", mb, mm, f"3P {maf}AF 15AT {micu}kA (冷卻分路)", 1, mdim, mdays])
    if ph:
        items.append(["欠相/逆相保護電驛", "47 (APR)", "ANLY", "APR-4", f"3Ø {mp} 欠相/逆相保護 1C", 1, "50×78×70", 7])
    if need_pt:
        items.append(["比壓器 (控制變壓器)", "PT1", "士林電機", pt["model"], f"乾式 1Ø {mp}/{acc} {pt['va']}VA ({pt['kg']}kg)", 1, pt["dim"], pt["days"]])
        items.append(["C-FUSE 保險絲", "F1-F4", "Europe", "10x38 500V", "一次/二次側保護用", 4, "Ø10×38", 14])
        items.append(["C-FUSE 座", "F1-F4", "山河電機", "SFKN-1", "1P 隱藏式 10x38", 4, "18×81×60", 5])
        ab, am, aaf, aicu, adim, _, adays = pick_mccb(acc, 15, 2)
        items.append(["無熔絲斷路器", "8A", ab, am, f"2P {aaf}AF 15AT {aicu}kA", 1, adim, adays])
    else:
        items.append(["C-FUSE 保險絲", "F1", "Europe", "10x38 500V", "控制保護用 2A", 1, "Ø10×38", 7])
        items.append(["C-FUSE 座", "F1", "山河電機", "SFKN-1", "1P 隱藏式 10x38", 1, "18×81×60", 5])
    if dcc != "無":
        items.append(["無熔絲斷路器 (DC)", "8D", "士林電機", "NF100-SN (DC)", "2P 100AF 15AT【訂貨式】", 1, "50×130×68", 14])
        items.append(["直流控制繼電器", "AX", "三菱電機" if use_m else "東元電機", "SRD-T5" if use_m else "RAM-4K", f"Coil {dcc}", 1, "43×75×100", 12])
        items.append(["蜂鳴器", "BZ2", "山河電機", "SZ-419", f"露出型 {dcc}", 1, "52×52×40", 5])
    if ft > 0 and ms_info:
        items.append([f"電磁開關 ({'油泵' if cm == '油泵冷卻 (OFWF)' else '風扇'})", f"MS1~MS{ft}", ms_info[0], ms_info[1], ms_info[3], ft, ms_info[7], ms_info[6]])
        items.append(["交流控制繼電器", "X1", "三菱電機" if use_m else "東元電機", "SR-T5" if use_m else "RAU-4", f"Coil {acc}", 1, "43×75×78", 7])
        if ola:
            items.append(["馬達超載警報電驛", "49X", "三菱電機" if use_m else "東元電機", "SR-T5" if use_m else "RAU-4", f"Coil {acc}", 1, "43×75×78", 7])
        items.append(["切換開關 (COS)", "COS1", "山河電機", "SC-68-0301", "600V 15A AUTO-OFF-MANUAL", 1, "54×54×55.5", 5])
        items.append(["按鈕開關", "PB1, PB2", "山河電機", "SB-305", "Ø30 1a1b (紅/綠各1)", 2, "32×36×58.4", 5])
        sl_t = [t for c, t in [(slr, "SL1"), (slg, "SL2"), (sly, "SL3")] if c]
        if sl_t:
            items.append(["指示燈", ", ".join(sl_t), "山河電機", "SP-301", f"Ø30 {acc} LED", len(sl_t), "40.8×40.8×77.4", 5])
        if cm == "油泵冷卻 (OFWF)":
            items.append(["延時時間電驛", "T1", "ANLY", "H3C-R", "AC/DC 24-240V (SET:10s)", 1, "48×48×68", 7])
    if oltc:
        items.append(["無熔絲斷路器", "80L", mb, mm, f"3P {maf}AF 15AT (OLTC)", 1, mdim, mdays])
        items.append(["時間電驛", "48T", "ANLY", "H3C-R", "AC/DC 24-240V", 1, "48×48×68", 7])
        items.append(["欠壓電驛", "27PT", "ANLY", "EP4-121505", "AC/DC 100-240V 2C", 1, "50×78×70", 10])
        items.append(["切換開關", "43R", "山河電機", "SC-68-0318", "LOCAL-REMOTE", 1, "54×54×71.5", 5])
        items.append(["切換開關", "7-24LR", "山河電機", "SC-68S-0303", "LOWER-RAISE", 1, "54×54×55.5", 5])
    if oilf:
        items.append(["無熔絲斷路器", "8F", mb, mm, f"3P {maf}AF 15AT (濾油機)", 1, mdim, mdays])
    if htr:
        items.append(["無熔絲斷路器", "8H", "士林電機", "NF100-SN", "2P 100AF 15AT", 1, "50×130×68", 7])
        items.append(["空間加熱器", "HEATER", "DBK", "Blizzard 200H 100W", "100-240V PTC 100W", 1, "35.3×158×64", 10])
        items.append(["濕度控制器", "HC", "FANDIS", "IGR35F", "R.H. 10-90% 1C", 1, "38×67×50", 14])
    if rtd and rch > 0:
        items.append(["測溫轉換器", "T-TRD", "明誼", "K-TAR2-ANCF", "PT100→4-20mA", rch, "27×129×72", 14])
        items.append(["可調電阻", "CL1", "台製", "130±1.0Ω 200W", "繞組匹配用", 1, "-", 10])
    if ap > 0:
        items.append(["故障指示器", f"30-1~30-{ap}", "不二電機", "TKL 120", f"{dcc if dcc != '無' else acc} 1a手動+2a自動", ap, "36×56×133", 14])
        items.append(["蜂鳴器", "BZ1", "山河電機", "SZ-419", f"露出型 {acc}", 1, "52×52×40", 5])
    if fl:
        items.append(["箱內照明燈", "FL", "台製", "T5 LED 10W", f"{acc} 10W", 1, "600×25×35", 3])
    if dsw:
        items.append(["門控開關", "DOOR-SW", "山河電機", "SMZ-6703", "微動開關 15A", 1, "49×18×28", 5])
    if tbb == "進口 PHOENIX CONTACT":
        items.append(["一般端子台", "TB1", "PHOENIX", "UDK 4", "630V 32A (詳見SH-08)", tb1_q, "6.2×47×63.5", 28])
        if bct_q > 0:
            items.append(["短路型端子台", "TB4 (BCT)", "PHOENIX", "URTK/S", "400V 41A (詳見SH-08)", bct_q, "8.2×51.5×72", 35])
            items.append(["短路橋接桿", "TB4 配件", "PHOENIX", "SB 4-RTK/S", "4P 短路橋接桿", bs, "-", 35])
    else:
        items.append(["一般端子台", "TB1", "山河電機", "SLB-30A", "AC 600V 30A 1P (詳見SH-08)", tb1_q, "10.2×33.5×38", 5])
        if bct_q > 0:
            scts_n = max(1, (bct_q + 11) // 12)
            items.append(["短路型端子台", "TBA (BCT)", "山河電機", "SCTS-102", f"AC 600V 30A 12P 整組式 (共{bct_q}P，詳見SH-08)", scts_n, "-", 5])

    dset = [str(x).upper() for x in st.session_state["deleted_tags"]]
    final_items = [r for r in items if not any(dk == str(r[1]).upper() or (len(dk) >= 2 and (dk in str(r[1]).upper() or dk in str(r[0]).upper())) for dk in dset)]
    for ci in st.session_state["custom_items"]:
        final_items.append([f"【客製追加】{ci.get('name') or '客製元件'}", ci.get("tag") or "OPT", ci.get("brand") or "指定廠牌", ci.get("model") or "TBD", ci.get("spec") or "客製追加", int(ci.get("qty") or 1), ci.get("dim") or "-", int(ci.get("days") or 14)])

    df = pd.DataFrame(final_items, columns=["名稱", "代號", "廠牌", "型式", "規格（依據公開型錄）", "數量", "尺寸 W×H×D(mm)", "預估交期(天)"])
    df.insert(0, "編號", range(1, len(df) + 1))
    cfg["mto_warnings"] = warns
    st.session_state.update({
        "bom_df": df, "tb_df": tb_df, "cfg": cfg,
        "svg_html": generate_schematic_svg(cfg, df), "layout_svg_html": generate_panel_layout_svg(cfg, df),
        "oltc_svg_html": generate_oltc_svg(cfg), "alarm_svg_html": generate_alarm_svg(cfg),
        "terminal_svg_html": generate_terminal_svg(cfg, tb_df),
        "dxf_bytes": generate_dxf_bytes(cfg, df, tb_df, ierr), "dxf_name": f"control_box_{rev.replace('.', '')}.dxf"
    })

# =========================================================
# 7. Undo / Reset / AI 更新處理
# =========================================================
if "pending_action" in st.session_state:
    act = st.session_state.pop("pending_action")
    if act == "undo" and st.session_state["state_history"]:
        restore_snapshot(st.session_state["state_history"].pop())
        st.session_state["last_ai_summary"] = "↩️ 已回復至上一步。"
        build_project_outputs()
    elif act == "reset":
        st.session_state["state_history"].append(take_snapshot())
        restore_snapshot({**DEFAULTS, "custom_items": [], "deleted_tags": [], "modified_items": {}})
        st.session_state["last_ai_summary"] = "🔄 已重設回預設規格。"
        build_project_outputs()

if "pending_ai_updates" in st.session_state:
    upd = st.session_state.pop("pending_ai_updates")
    atype = upd.get("action", "update")
    reply = upd.get("ai_reply") or "已完成處理。"
    if atype == "chat":
        st.session_state["last_ai_summary"] = reply
    elif atype == "undo" and st.session_state["state_history"]:
        restore_snapshot(st.session_state["state_history"].pop())
        st.session_state["last_ai_summary"] = "↩️ 已回復上一步。"
        build_project_outputs()
    elif atype == "reset":
        st.session_state["state_history"].append(take_snapshot())
        restore_snapshot({**DEFAULTS, "custom_items": [], "deleted_tags": [], "modified_items": {}})
        st.session_state["last_ai_summary"] = "🔄 已重設回預設規格。"
        build_project_outputs()
    else:
        st.session_state["state_history"].append(take_snapshot())
        for k, opts, sk in [("main_power", MAIN_POWER_OPTS, "w_main_power"), ("req_icu", ICU_OPTS, "w_req_icu"), ("ac_ctrl", AC_CTRL_OPTS, "w_ac_ctrl"), ("dc_ctrl", DC_CTRL_OPTS, "w_dc_ctrl"), ("cooling_mode", COOLING_MODE_OPTS, "w_cooling_mode"), ("ms_brand", MS_BRAND_OPTS, "w_ms_brand"), ("bct_poles", BCT_POLE_OPTS, "w_bct_poles"), ("tb_brand", TB_BRAND_OPTS, "w_tb_brand"), ("rev_tag", REV_OPTS, "w_rev_tag")]:
            if upd.get(k) in opts:
                st.session_state[sk] = upd[k]
        for k, sk, lo, hi, is_f in [("fan_total", "w_fan_total", 0, 8, False), ("fan_fla", "w_fan_fla", 0.1, 24.0, True), ("bct_sets", "w_bct_sets", 0, 12, False), ("rtd_ch", "w_rtd_ch", 1, 8, False), ("alarm_points", "w_alarm_points", 0, 24, False)]:
            if isinstance(upd.get(k), (int, float)):
                st.session_state[sk] = max(lo, min(hi, float(upd[k]) if is_f else int(upd[k])))
        for bk in ["has_oltc", "has_oil_filter", "has_heater", "has_rtd", "has_ol_alarm", "has_phase_prot", "has_sl_r", "has_sl_g", "has_sl_y", "has_fl", "has_door_sw"]:
            if isinstance(upd.get(bk), bool):
                st.session_state[f"w_{bk}"] = upd[bk]
        if isinstance(upd.get("delete_bom_tags"), list):
            for t in upd["delete_bom_tags"]:
                if t and t not in st.session_state["deleted_tags"]:
                    st.session_state["deleted_tags"].append(str(t))
        if isinstance(upd.get("add_custom_items"), list):
            st.session_state["custom_items"].extend(upd["add_custom_items"])
        st.session_state["last_ai_summary"] = reply
        build_project_outputs()

# =========================================================
# 8. 側邊欄與四大主分頁
# =========================================================
with st.sidebar:
    st.header("🔑 AI 知識庫設定")
    try:
        default_key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        default_key = ""
    if default_key:
        api_key = default_key
        st.success("✅ 已載入雲端 API Key（免輸入即可使用）")
    else:
        api_key = st.text_input("貼上你的 Gemini API Key", type="password", placeholder="AIzaSy...")
    st.caption(f"模型：`{MODEL_NAME}`")
    st.divider()
    catalog_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalogs")
    pdf_files = sorted(glob.glob(os.path.join(catalog_dir, "*.pdf")))
    if pdf_files:
        st.success(f"已偵測到 {len(pdf_files)} 份型錄 PDF")
    else:
        st.warning("`catalogs/` 資料夾尚無 PDF（模組 1~3 仍可正常運作）")

st.title("⚡ 重電控制箱智慧設計與 ECO 輔助系統（單檔完整版）")
st.caption("SH-04~SH-08 五頁圖面 ｜ 3D 立體盤面與深度干涉檢查 ｜ DXF 防呆 ｜ ECO 評估 ｜ 型錄 RAG")

tab1, tab2, tab3, tab4 = st.tabs(["1️⃣ 型錄選型＋圖面與 3D", "2️⃣ DXF 防呆與比對", "3️⃣ ECO 缺料評估", "4️⃣ 型錄 AI 問答 (RAG)"])

with tab1:
    c1, c2, c3, c4 = st.columns(4)
    c1.selectbox("主電源電壓 (3Ø 3W)", MAIN_POWER_OPTS, key="w_main_power")
    c2.selectbox("啟斷容量 Icu (kA)", ICU_OPTS, key="w_req_icu")
    c3.selectbox("AC 控制電壓", AC_CTRL_OPTS, key="w_ac_ctrl")
    c4.selectbox("DC 警報電源", DC_CTRL_OPTS, key="w_dc_ctrl")

    f0, f1, f2, f3, f4 = st.columns([1.3, 1, 1, 1, 1.4])
    f0.selectbox("冷卻方式", COOLING_MODE_OPTS, key="w_cooling_mode")
    f1.number_input("馬達總數 (台)", 0, 8, step=1, key="w_fan_total")
    f2.number_input("單台 FLA (A)", 0.1, 24.0, step=0.1, key="w_fan_fla")
    f3.number_input("單台 LRA (A)", 0.5, 200.0, step=0.5, key="w_fan_lra")
    f4.selectbox("電磁開關品牌", MS_BRAND_OPTS, key="w_ms_brand")

    s1, s2, s3 = st.columns(3)
    with s1:
        st.checkbox("超載警報 (49X)", key="w_has_ol_alarm")
        st.checkbox("欠逆相保護 (47 / APR-4)", key="w_has_phase_prot")
        st.number_input("BCT 組數", 0, 12, step=1, key="w_bct_sets")
        st.selectbox("每組 BCT 點數", BCT_POLE_OPTS, key="w_bct_poles")
    with s2:
        st.checkbox("OLTC 迴路 (SH-06)", key="w_has_oltc")
        st.checkbox("活線濾油機 (8F)", key="w_has_oil_filter")
        st.checkbox("防潮加熱器 + 濕控", key="w_has_heater")
        st.checkbox("測溫轉換 (明誼 K-TAR2)", key="w_has_rtd")
        if st.session_state["w_has_rtd"]:
            st.number_input("測溫通道數", 1, 8, step=1, key="w_rtd_ch")
    with s3:
        st.number_input("故障指示器點數 (SH-07)", 0, 24, step=2, key="w_alarm_points")
        st.radio("端子台品牌", TB_BRAND_OPTS, horizontal=True, key="w_tb_brand")
        st.selectbox("圖面版次", REV_OPTS, key="w_rev_tag")
        st.checkbox("🧪 植入 DXF 防呆測試錯誤", key="w_inject_err")

    b1, b2, b3 = st.columns([2, 1, 1])
    if b1.button("🚀 生成五頁圖面 (SH-04~SH-08)、3D 視圖與材料表", type="primary", use_container_width=True):
        st.session_state["state_history"].append(take_snapshot())
        st.session_state.pop("last_ai_summary", None)
        build_project_outputs()
    if b2.button(f"↩️ 回復上一步 ({len(st.session_state['state_history'])})", disabled=(len(st.session_state["state_history"]) == 0), use_container_width=True):
        st.session_state["pending_action"] = "undo"; st.rerun()
    if b3.button("🔄 重設預設值", use_container_width=True):
        st.session_state["pending_action"] = "reset"; st.rerun()

    if "bom_df" in st.session_state:
        df, tb_df, cfg = st.session_state["bom_df"], st.session_state["tb_df"], st.session_state["cfg"]
        st.divider()
        st.success(f"🤖 **AI 工程師回覆**：{st.session_state['last_ai_summary']}" if "last_ai_summary" in st.session_state else "✅ 已生成 SH-04~SH-08 五頁圖面、3D 盤面與材料表！")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("器材項目", f"{len(df)} 項")
        m2.metric("端子台總 P 數", f"{len(tb_df)} P")
        m3.metric("最長交期", f"{df['預估交期(天)'].max()} 天")
        m4.metric(f"PT1 ({cfg['pt_va']}VA)" if cfg["need_pt"] else "控制常時負載", f"{cfg['total_hold_va'] + (cfg['max_inrush_va'] if cfg['need_pt'] else 0):.0f} VA")
        for w in cfg["mto_warnings"]:
            st.warning(f"⚠️ {w}")

        v1, v2, v3, v4, v5, v6 = st.tabs(["⚡ SH-05 展開圖", "🗄️ SH-04 配置圖", "⚙️ SH-06 OLTC", "🚨 SH-07 警報", "🔌 SH-08 端子台", "🧊 3D 盤面與干涉"])
        with v1:
            st.markdown(st.session_state["svg_html"], unsafe_allow_html=True)
        with v2:
            st.markdown(st.session_state["layout_svg_html"], unsafe_allow_html=True)
        with v3:
            st.markdown(st.session_state["oltc_svg_html"], unsafe_allow_html=True)
        with v4:
            st.markdown(st.session_state["alarm_svg_html"], unsafe_allow_html=True)
        with v5:
            st.markdown(st.session_state["terminal_svg_html"], unsafe_allow_html=True)
            st.dataframe(tb_df, use_container_width=True, hide_index=True)
        with v6:
            render_3d_panel_tab(cfg, df)

        d1, d2, d3 = st.columns(3)
        d1.download_button("📐 下載 AutoCAD (.dxf)", st.session_state["dxf_bytes"], st.session_state["dxf_name"], "application/dxf", type="primary")
        d2.download_button("📥 匯出 BOM (.csv)", df.to_csv(index=False).encode("utf-8-sig"), "control_box_bom.csv", "text/csv")
        d3.download_button("🔌 匯出端子台 (.csv)", tb_df.to_csv(index=False).encode("utf-8-sig"), "control_box_terminals.csv", "text/csv")
        st.dataframe(df, use_container_width=True, hide_index=True)

    st.divider()
    with st.form("ai_edit_form", clear_on_submit=True):
        ai_in = st.text_input("💬 AI 自由設計助理：", placeholder="例如：加上 OLTC 迴路、改用三菱 MS-T 系列、端子台改山河...")
        if st.form_submit_button("✨ 送出給 AI 執行", type="primary"):
            if not api_key:
                st.warning("⚠️ 請先在左側欄貼上 Gemini API Key！")
            elif ai_in.strip():
                cur_s = {k.replace("w_", ""): st.session_state[k] for k in DEFAULTS}
                prompt = f"你是重電控制箱設計工程師，依目前設定 {json.dumps(cur_s, ensure_ascii=False)} 解析使用者需求並只回傳純 JSON（action: update/chat/undo/reset, ai_reply, 以及欲修改之欄位）。使用者輸入：{ai_in}"
                try:
                    client = genai.Client(api_key=api_key)
                    resp = client.models.generate_content(model=MODEL_NAME, contents=prompt, config=types.GenerateContentConfig(response_mime_type="application/json"))
                    parsed = json.loads(re.sub(r"^```json\s*|\s*```$", "", resp.text.strip()))
                    st.session_state["pending_ai_updates"] = parsed
                    st.rerun()
                except Exception as e:
                    st.error(f"AI 錯誤：{e}")

with tab2:
    u1, u2 = st.columns(2)
    f_old = u1.file_uploader("上傳舊版 / 單圖檢查 (.dxf)", type=["dxf"], key="da")
    f_new = u2.file_uploader("上傳新版比對 (.dxf，選填)", type=["dxf"], key="db")
    if f_old:
        ia = parse_dxf_info(f_old)
        errs = []
        ms_q = sum(d["qty"] for t, d in ia["bom_items"].items() if t.startswith("MS"))
        if ia["sch_fan_count"] != ms_q:
            errs.append(f"🚨 馬達數量矛盾：線路圖 {ia['sch_fan_count']} vs. BOM {ms_q}")
        if ia["sch_items"].get("SCH_MAIN_VOLTAGE") and ia["tb_note"].get("TB_SOURCE_VOLTAGE") and ia["sch_items"]["SCH_MAIN_VOLTAGE"] != ia["tb_note"]["TB_SOURCE_VOLTAGE"]:
            errs.append("🚨 跨頁電壓標示矛盾！")
        if errs:
            for e in errs:
                st.error(e)
        else:
            st.success("✅ 單圖自我防呆通過！")
        if f_new:
            ib = parse_dxf_info(f_new)
            diffs = [{"代號": t, "舊版": str(ia["bom_items"].get(t, "-")), "新版": str(ib["bom_items"].get(t, "-"))} for t in sorted(set(ia["bom_items"]) | set(ib["bom_items"])) if ia["bom_items"].get(t) != ib["bom_items"].get(t)]
            st.dataframe(pd.DataFrame(diffs), use_container_width=True, hide_index=True) if diffs else st.success("✅ 無規格異動。")

with tab3:
    if "bom_df" not in st.session_state:
        st.warning("⚠️ 請先在分頁 1 生成材料表。")
    else:
        dfb = st.session_state["bom_df"]
        c1, c2 = st.columns(2)
        tm = c1.selectbox("選擇模擬缺料型式", dfb["型式"].unique())
        dl = c2.slider("額外延誤天數", 7, 60, 21, 7)
        if st.button("🔍 執行 ECO 風險分析", type="primary"):
            row = dfb[dfb["型式"] == tm].iloc[0]
            nd = int(row["預估交期(天)"]) + dl
            st.error(f"🚨 `{row['廠牌']} {tm}` 延誤後總交期達 **{nd} 天**！")
            if tm in ALT_DATABASE:
                alt = ALT_DATABASE[tm]
                st.success(f"✅ 建議替代：**{alt['alt_brand']} `{alt['alt_model']}`**（交期 {alt['alt_lead_days']} 天，挽回 {nd - alt['alt_lead_days']} 天）")
                st.info(alt["note"])
            else:
                st.warning("尚無預設跨牌替代規則，請至分頁 4 查型錄。")

with tab4:
    if not pdf_files:
        st.error("❌ 請將型錄 PDF 放入 `control_box_ai/catalogs/`。")
    else:
        pages = load_catalog_pages(catalog_dir)
        uq = st.text_input("請輸入電控規格問題：", placeholder="例如：三菱 S-T12 寬度幾 mm？")
        if st.button("🔎 檢索型錄並回答", type="primary"):
            if not api_key:
                st.warning("⚠️ 請先貼上 Gemini API Key！")
            elif uq.strip():
                top = retrieve_relevant_pages(uq, pages, 6)
                if not top:
                    st.warning("找不到相關頁面。")
                else:
                    ctx = "\n\n---\n\n".join([f"【{p['source']} 第 {p['page']} 頁】\n{p['text'][:2500]}" for p in top])
                    try:
                        resp = genai.Client(api_key=api_key).models.generate_content(model=MODEL_NAME, contents=f"依以下型錄用繁體中文作答並標註頁碼：\n{ctx}\n\n問題：{uq}")
                        st.markdown(resp.text)
                    except Exception as e:
                        st.error(f"API 錯誤：{e}")
