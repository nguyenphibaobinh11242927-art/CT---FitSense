"""Module Bảng nhiệt Phục hồi Nhóm cơ (Muscle Heatmap View - SCRUM-26).

Trực quan hóa mô hình giải phẫu cơ thể và thời gian đếm ngược hồi phục sinh lý
(48h nhóm cơ lớn, 24h nhóm cơ nhỏ), tự động đồng bộ từ lịch sử buổi tập.
"""
from __future__ import annotations

import streamlit as st

from src.muscle_recovery import build_recovery_heatmap, collect_streamlit_history


def render_heatmap_view():
    """Hiển thị mô hình giải phẫu bảng nhiệt cơ bắp và ma trận đếm ngược phục hồi."""
    st.header("🔥 Bảng nhiệt Phục hồi Nhóm cơ (Muscle Heatmap Matrix)")
    st.caption(
        "Mô hình giải phẫu & ma trận đếm ngược phục hồi sinh lý "
        "(48h cho nhóm cơ lớn · 24h cho nhóm cơ nhỏ & cốt lõi)."
    )

    history, evaluations = collect_streamlit_history(st.session_state)
    theme = st.session_state.get("app_theme", "dark")
    catalog = st.session_state.get("exercise_library")

    heatmap = build_recovery_heatmap(
        history,
        evaluations,
        catalog=catalog,
        theme="light" if theme == "light" else "dark",
    )
    muscles = heatmap["muscles"]
    summary = heatmap["summary"]

    # Đồng bộ ngược lại session_state["muscle_recovery"] để các view khác đọc thống nhất
    st.session_state["muscle_recovery"] = {
        m["name"]: {
            "muscle_key": m["muscle_key"],
            "recovery_pct": m["recovery_pct"],
            "hours_left": m["hours_left"],
            "recovery_hours_needed": m["recovery_hours_needed"],
            "countdown_text": m["countdown_text"],
            "status": m["status"],
            "color": m["color"],
        }
        for m in muscles
    }

    # Tổng quan nhanh
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("🟢 Sẵn sàng tập", f"{summary['ready_count']}/{summary['total_muscles']} nhóm")
    s2.metric("🟡 Đang hồi phục", f"{summary['recovering_count']} nhóm")
    s3.metric("🔴 Cần nghỉ ngơi", f"{summary['fatigued_count']} nhóm")
    s4.metric("⚡ Phục hồi trung bình", f"{summary['avg_recovery_pct']}%")

    st.info(f"💡 **Khuyến nghị hôm nay:** {heatmap['recommendation']}")

    # 1. Mô hình giải phẫu trực quan hóa 10 nhóm cơ
    st.subheader("1. Mô hình Giải phẫu Phục hồi Cơ bắp (Mặt trước & Mặt sau)")
    col_svg, col_legend = st.columns([1.4, 1], gap="medium")
    with col_svg:
        st.image(heatmap["svg"], use_container_width=True)
    with col_legend:
        with st.container(border=True):
            st.markdown("**🎨 Thang màu phục hồi sinh lý**")
            st.markdown("🟢 **85% – 100%:** Sẵn sàng tập luyện")
            st.markdown("🟡 **50% – 84%:** Đang hồi phục")
            st.markdown("🔴 **0% – 49%:** Mỏi cơ / Cần nghỉ ngơi")
            st.markdown("---")
            st.markdown("**⏱️ Chu kỳ hồi phục chuẩn (CT P5)**")
            st.markdown("- **Nhóm cơ lớn (48h):** Ngực, Lưng & Xô, Đùi trước, Đùi sau, Mông")
            st.markdown("- **Nhóm cơ nhỏ & Core (24h):** Vai, Tay trước, Tay sau, Bụng & Core, Bắp chân")

    st.markdown("---")
    st.subheader("2. Ma trận Đếm ngược Hồi phục Chi tiết (10 Nhóm cơ)")

    cols = st.columns(4)
    for idx, m in enumerate(muscles):
        col = cols[idx % 4]
        pct = m["recovery_pct"]
        badge = "🟢" if pct >= 85 else ("🟡" if pct >= 50 else "🔴")
        size_label = "Cơ lớn · 48h" if m["size_group"] == "large" else "Cơ nhỏ · 24h"

        with col:
            with st.container(border=True):
                st.markdown(f"**{badge} {m['name']}**")
                st.caption(size_label)
                st.progress(pct / 100.0)
                st.write(f"Phục hồi: **{pct}%** · {m['status']}")
                st.caption(f"⏱️ `{m['countdown_text']}`")
                if m.get("last_exercise"):
                    st.caption(f"Bài gần nhất: {m['last_exercise']}")

    st.markdown("---")
    st.subheader("3. Khuyến nghị Phân bổ Nhóm cơ Hôm nay")
    ready_names = [m["name"] for m in heatmap["ready_muscles"]]
    rest_names = [m["name"] for m in heatmap["recovering_muscles"] + heatmap["fatigued_muscles"]]

    c_rec1, c_rec2 = st.columns(2)
    with c_rec1:
        ready_md = ", ".join(f"`{n}`" for n in ready_names) if ready_names else "Chưa có nhóm cơ nào đạt ≥85%."
        st.success(f"✅ **NÊN TẬP HÔM NAY (≥85%):**\n\n{ready_md}")
    with c_rec2:
        rest_md = ", ".join(f"`{n}`" for n in rest_names) if rest_names else "Tất cả 10 nhóm cơ đều đã sẵn sàng!"
        st.warning(f"⚠️ **ĐANG HỒI PHỤC / CẦN NGHỈ (<85%):**\n\n{rest_md}")