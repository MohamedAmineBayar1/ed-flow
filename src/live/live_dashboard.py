"""Modern Hospital Emergency Department Operations Tracking Board.

Clinical telemetry dashboard featuring:
- Real-time ED census and acute occupancy gauges
- Patient registration triggering multi-agent pipeline
- Priority-ranked ESI waiting queue with dynamic SLA alerts
- Interactive bed grid for SAUV, BOX, DESK, UHD, USR with downstream transfers
- Real-time audit trail of agent reasoning
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import streamlit as st
import pandas as pd

from live.db_access import DatabaseManager, default_db
from live.live_ed_state import LiveEDState
from live.live_pipeline import LiveOperationalPipeline

# Clinical SLA maximum delays in minutes by gravity code 1-5
SLA_TARGETS_MINUTES = {
    1: 0.0,
    2: 15.0,
    3: 30.0,
    4: 60.0,
    5: 120.0,
}

SEVERITY_LABELS = {
    1: "Code 1 - Dechocage / Detresse Vitale Immediate (SLA: 0 min)",
    2: "Code 2 - Tres Urgent / Risque d'Instabilite (SLA: 15 min)",
    3: "Code 3 - Urgent / Etat Stable avec Soins Requis (SLA: 30 min)",
    4: "Code 4 - Moins Urgent / Consultation Simple (SLA: 60 min)",
    5: "Code 5 - Non Urgent / Pathologie Benigne (SLA: 120 min)",
}

UNIT_DESCRIPTIONS = {
    "SAUV": "Salle d'Accueil des Urgences Vitales (Déchocage)",
    "BOX": "Box de Consultation Médecin",
    "DESK": "Bureau / Circuit Court Ambulatoire",
    "UHD": "Unité d'Hospitalisation de Courte Durée (< 24h)",
    "USR": "Unité de Surveillance Rapprochée (Soins Continus)",
}


def _format_elapsed(minutes: float) -> str:
    """Format elapsed minutes into hospital telemetry format."""
    if minutes < 1.0:
        return "< 1m"
    if minutes < 60.0:
        return f"{int(minutes)}m"
    hours = int(minutes // 60)
    mins = int(minutes % 60)
    return f"{hours}h {mins:02d}m"


def render_live_dashboard(db: DatabaseManager | None = None) -> None:
    """Render the hospital-grade ED tracking board in Streamlit."""
    db = db or default_db
    live_state = LiveEDState(db)
    pipeline = LiveOperationalPipeline(db=db, live_state=live_state)

    # -------------------------------------------------------------------
    # High-Density Clinical Command Center CSS
    # -------------------------------------------------------------------
    st.markdown(
        """
        <style>
        /* Modern Clinical Theme */
        .telemetry-banner {
            background: linear-gradient(135deg, #0b1329 0%, #111e38 100%);
            border: 1px solid #1e293b;
            border-left: 6px solid #2563eb;
            border-radius: 12px;
            padding: 1.25rem 1.5rem;
            color: #f8fafc;
            margin-bottom: 1.25rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            box-shadow: 0 4px 12px rgba(0, 0, 0, 0.15);
        }
        .live-dot {
            height: 10px;
            width: 10px;
            background-color: #10b981;
            border-radius: 50%;
            display: inline-block;
            box-shadow: 0 0 8px #10b981;
            margin-right: 6px;
            animation: pulse-dot 1.8s infinite;
        }
        @keyframes pulse-dot {
            0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); }
            70% { transform: scale(1.1); box-shadow: 0 0 0 8px rgba(16, 185, 129, 0); }
            100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }
        }
        .clinical-kpi {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
            padding: 1rem 1.25rem;
            box-shadow: 0 1px 3px rgba(0,0,0,0.04);
            border-top: 4px solid #3b82f6;
        }
        .clinical-kpi.danger { border-top-color: #ef4444; }
        .clinical-kpi.warning { border-top-color: #f59e0b; }
        .clinical-kpi.success { border-top-color: #10b981; }

        /* Severity & Priority Badges */
        .pill-prio {
            display: inline-block;
            font-size: 0.78rem;
            font-weight: 700;
            padding: 3px 8px;
            border-radius: 6px;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .prio-1 { background: #fee2e2; color: #991b1b; border: 1px solid #f87171; }
        .prio-2 { background: #ffedd5; color: #9a3412; border: 1px solid #fb923c; }
        .prio-3 { background: #fef9c3; color: #854d0e; border: 1px solid #facc15; }
        .prio-4 { background: #dcfce7; color: #166534; border: 1px solid #4ade80; }
        .prio-5 { background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; }

        .sla-pill {
            display: inline-block;
            font-size: 0.75rem;
            font-weight: 600;
            padding: 2px 7px;
            border-radius: 4px;
        }
        .sla-ok { background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; }
        .sla-warn { background: #fffbeb; color: #92400e; border: 1px solid #fde68a; }
        .sla-breach { background: #fef2f2; color: #b91c1c; border: 1px solid #fca5a5; font-weight: 700; }

        /* Bed Cards */
        .bed-card-occupied {
            background: #ffffff;
            border: 1px solid #fca5a5;
            border-left: 5px solid #ef4444;
            border-radius: 8px;
            padding: 10px 12px;
            margin-bottom: 8px;
            box-shadow: 0 2px 5px rgba(239, 68, 68, 0.07);
        }
        .bed-card-available {
            background: #f8fafc;
            border: 2px dashed #cbd5e1;
            border-radius: 8px;
            padding: 12px;
            text-align: center;
            margin-bottom: 8px;
            color: #64748b;
        }
        .queue-item {
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 12px;
            margin-bottom: 8px;
            transition: all 0.2s ease;
            box-shadow: 0 1px 3px rgba(0,0,0,0.03);
        }
        .queue-item:hover {
            border-color: #94a3b8;
            box-shadow: 0 4px 6px -1px rgba(0,0,0,0.08);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    now = datetime.now()
    now_ts = now.timestamp()
    occupancy_data = db.get_resource_occupancy()
    waiting_patients = db.get_waiting_patients()

    # Calculate overall metrics
    total_occupied = sum(u["occupied"] for u in occupancy_data.values())
    total_capacity = sum(u["total"] for u in occupancy_data.values())
    occupancy_rate = (total_occupied / total_capacity * 100) if total_capacity else 0

    # Count SLA violations
    sla_breaches = 0
    sla_approaching = 0
    for p in waiting_patients:
        sev = p["severity"]
        target = SLA_TARGETS_MINUTES.get(sev, 60.0)
        elapsed = (now_ts - p["arrival_timestamp"]) / 60.0
        if elapsed > target:
            sla_breaches += 1
        elif elapsed > (target * 0.7):
            sla_approaching += 1

    # -------------------------------------------------------------------
    # Top Live Header Telemetry Banner
    # -------------------------------------------------------------------
    st.markdown(
        f"""
        <div class="telemetry-banner">
            <div>
                <div style="font-size: 0.8rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.08em;">
                    <span class="live-dot"></span>ED Clinical Tracking Board & Bed Telemetry
                </div>
                <div style="font-size: 1.6rem; font-weight: 700; color: #ffffff; margin-top: 2px;">
                     — Urgences Opérationnelles
                </div>
            </div>
            <div style="text-align: right;">
                <div style="font-size: 0.8rem; color: #94a3b8;">Horloge Murale UTC+1</div>
                <div style="font-size: 1.5rem; font-weight: 700; color: #38bdf8; font-family: monospace;">
                    {now.strftime('%H:%M:%S')}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Flash alert banners
    if st.session_state.get("auto_admit_msg"):
        st.success(st.session_state.pop("auto_admit_msg"), icon="🎉")
    if st.session_state.get("toast_msg"):
        st.info(st.session_state.pop("toast_msg"), icon="ℹ️")
    if st.session_state.get("err_msg"):
        st.error(st.session_state.pop("err_msg"), icon="🚨")

    # -------------------------------------------------------------------
    # Clinical KPI Overview Row
    # -------------------------------------------------------------------
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        st.markdown(
            f"""
            <div class="clinical-kpi {'danger' if sla_breaches > 0 else ('warning' if sla_approaching > 0 else 'success')}">
                <div style="font-size: 0.78rem; color: #64748b; font-weight: 600; text-transform: uppercase;">File d'Attente Triage</div>
                <div style="font-size: 1.8rem; font-weight: 800; color: #0f172a;">{len(waiting_patients)} <span style="font-size: 0.9rem; font-weight: 500; color: #64748b;">patients</span></div>
                <div style="font-size: 0.8rem; margin-top: 4px;">
                    {'🔴 ' + str(sla_breaches) + ' Dépassements SLA' if sla_breaches else ('🟠 ' + str(sla_approaching) + ' SLA Limite' if sla_approaching else '🟢 Délais Conformité Normale')}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with k2:
        st.markdown(
            f"""
            <div class="clinical-kpi {'danger' if occupancy_rate >= 85 else ('warning' if occupancy_rate >= 65 else 'success')}">
                <div style="font-size: 0.78rem; color: #64748b; font-weight: 600; text-transform: uppercase;">Occupation Globale Lits</div>
                <div style="font-size: 1.8rem; font-weight: 800; color: #0f172a;">{total_occupied} <span style="font-size: 1rem; font-weight: 500; color: #64748b;">/ {total_capacity}</span></div>
                <div style="font-size: 0.8rem; margin-top: 4px;">Taux de charge: <b>{occupancy_rate:.0f}%</b></div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with k3:
        sauv_occ = occupancy_data["SAUV"]["occupied"]
        sauv_tot = occupancy_data["SAUV"]["total"]
        st.markdown(
            f"""
            <div class="clinical-kpi {'danger' if sauv_occ >= sauv_tot else 'success'}">
                <div style="font-size: 0.78rem; color: #64748b; font-weight: 600; text-transform: uppercase;">Déchocage Vital (SAUV)</div>
                <div style="font-size: 1.8rem; font-weight: 800; color: {'#ef4444' if sauv_occ >= sauv_tot else '#0f172a'};">{sauv_occ} / {sauv_tot}</div>
                <div style="font-size: 0.8rem; margin-top: 4px;">{'🚨 SATURÉ (Attente Obligatoire)' if sauv_occ >= sauv_tot else f'{sauv_tot - sauv_occ} lit(s) disponible(s)'}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with k4:
        box_occ = occupancy_data["BOX"]["occupied"]
        box_tot = occupancy_data["BOX"]["total"]
        st.markdown(
            f"""
            <div class="clinical-kpi {'warning' if box_occ >= box_tot else 'success'}">
                <div style="font-size: 0.78rem; color: #64748b; font-weight: 600; text-transform: uppercase;">Box Médecin (Consultation)</div>
                <div style="font-size: 1.8rem; font-weight: 800; color: #0f172a;">{box_occ} / {box_tot}</div>
                <div style="font-size: 0.8rem; margin-top: 4px;">{'⚠️ Tous les box occupés' if box_occ >= box_tot else f'{box_tot - box_occ} box disponible(s)'}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # Command Bar
    col_act1, col_act2, _ = st.columns([1.2, 1.5, 3])
    with col_act1:
        if st.button("🔄 Actualiser Tableau", use_container_width=True):
            st.rerun()
    with col_act2:
        if st.button("⚡ Injecter Patients Démo", use_container_width=True):
            _seed_demo_patients(pipeline)
            st.session_state["toast_msg"] = "Patients de démonstration générés avec succès !"
            st.rerun()

    st.markdown("<div style='margin-bottom: 1rem;'></div>", unsafe_allow_html=True)

    # -------------------------------------------------------------------
    # Main Tabs: 1. Tableau de Bord Opérationnel | 2. Admission Patient | 3. Audit Agents
    # -------------------------------------------------------------------
    tab_board, tab_reg, tab_audit = st.tabs([
        "🏥 Vue Opérationnelle (Lits & File Prioritaire)",
        "➕ Enregistrement / Triage Patient",
        "🧠 Traçabilité & Décisions des Agents",
    ])

    # -------------------------------------------------------------------
    # TAB 1: Live Operational Tracking Board
    # -------------------------------------------------------------------
    with tab_board:
        col_queue, col_beds = st.columns([1.3, 1.7])

        # --- LEFT: Priority-Sorted Queue ---
        with col_queue:
            st.markdown(
                f"""
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <span style="font-size: 1.15rem; font-weight: 700; color: #0f172a;">⏳ File d'Attente ({len(waiting_patients)})</span>
                    <span style="font-size: 0.78rem; color: #64748b;">Triée par <b>Priorité Agent</b></span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if not waiting_patients:
                st.info("Aucun patient en attente dans la file.")
            else:
                for p in waiting_patients:
                    pid = p["patient_id"]
                    name = p["name"]
                    age = p["age"]
                    sev = p["severity"]
                    prio = p["triage_priority"] or sev
                    complaint = p["chief_complaint"]
                    target_dest = p.get("primary_destination") or "En cours"
                    elapsed_min = max(0.0, (now_ts - p["arrival_timestamp"]) / 60.0)
                    target_sla = SLA_TARGETS_MINUTES.get(sev, 60.0)

                    # SLA format badge
                    if elapsed_min > target_sla:
                        sla_badge = f'<span class="sla-pill sla-breach">🚨 SLA Dépassé ({_format_elapsed(elapsed_min)} / {int(target_sla)}m)</span>'
                    elif elapsed_min > (target_sla * 0.7):
                        sla_badge = f'<span class="sla-pill sla-warn">⚠️ Limite SLA ({_format_elapsed(elapsed_min)} / {int(target_sla)}m)</span>'
                    else:
                        sla_badge = f'<span class="sla-pill sla-ok">⏱️ Conforme ({_format_elapsed(elapsed_min)} / {int(target_sla)}m)</span>'

                    st.markdown(
                        f"""
                        <div class="queue-item">
                            <div style="display: flex; justify-content: space-between; align-items: flex-start;">
                                <div>
                                    <span style="font-weight: 700; font-size: 1rem; color: #0f172a;">#{pid} {name}</span>
                                    <span style="color: #64748b; font-size: 0.85rem;"> • {age} ans</span>
                                </div>
                                <div>
                                    <span class="pill-prio prio-{prio}">Priorité {prio}</span>
                                </div>
                            </div>
                            <div style="font-size: 0.85rem; color: #334155; margin-top: 6px;">
                                <b>Motif:</b> {complaint}
                            </div>
                            <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 8px; font-size: 0.8rem; color: #64748b;">
                                <span>Cible: <b style="color: #2563eb;">{target_dest}</b> (Gravité {sev})</span>
                                {sla_badge}
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

        # --- RIGHT: Per-Unit Real-Time Bed Grid ---
        with col_beds:
            st.markdown(
                """
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <span style="font-size: 1.15rem; font-weight: 700; color: #0f172a;">🛏️ Occupation & Lits par Unité</span>
                    <span style="font-size: 0.78rem; color: #64748b;">Flux Aval & Libérations</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            units = ["SAUV", "BOX", "DESK", "UHD", "USR"]
            for unit in units:
                unit_slots = db.get_resources_by_unit(unit)
                occ = occupancy_data.get(unit, {}).get("occupied", 0)
                tot = occupancy_data.get(unit, {}).get("total", len(unit_slots))
                unit_desc = UNIT_DESCRIPTIONS.get(unit, "")

                unit_color = "#ef4444" if (occ >= tot and unit in ["SAUV", "BOX"]) else ("#f59e0b" if occ > 0 else "#10b981")
                expander_title = f"**{unit}** — {occ} / {tot} Lits Occupés ({unit_desc})"

                with st.expander(expander_title, expanded=(unit in ["SAUV", "BOX"] or occ > 0)):
                    slot_cols = st.columns(min(len(unit_slots), 4) or 1)
                    for idx, res in enumerate(unit_slots):
                        col_idx = idx % len(slot_cols)
                        with slot_cols[col_idx]:
                            res_id = res["resource_id"]
                            status = res["status"]
                            patient = res.get("patient")

                            if status == "OCCUPIED" and patient:
                                arr_ts = patient.get("arrival_timestamp", now_ts)
                                elapsed_tx = max(0.0, (now_ts - arr_ts) / 60.0)
                                sec_dest = patient.get("secondary_destination")
                                prio_val = patient.get("triage_priority", patient["severity"])

                                st.markdown(
                                    f"""
                                    <div class="bed-card-occupied">
                                        <div style="display: flex; justify-content: space-between; font-weight: 700;">
                                            <span>{res_id}</span>
                                            <span class="pill-prio prio-{prio_val}">P{prio_val}</span>
                                        </div>
                                        <div style="font-weight: 600; color: #0f172a; margin-top: 4px; font-size: 0.9rem;">
                                            #{patient['patient_id']} {patient['name']} ({patient['age']}a)
                                        </div>
                                        <div style="font-size: 0.78rem; color: #64748b; margin-top: 2px;">
                                            ⏱️ Séjour: <b>{_format_elapsed(elapsed_tx)}</b><br>
                                            Destination Aval: <b style="color: #2563eb;">{sec_dest or 'SORTIE'}</b>
                                        </div>
                                    </div>
                                    """,
                                    unsafe_allow_html=True,
                                )

                                # Downstream Clinical Transfer Button
                                if sec_dest in ["DESK", "UHD", "USR"] and unit in ["BOX", "SAUV"]:
                                    if st.button(f"➡️ Vers {sec_dest}", key=f"btn_tx_{res_id}", use_container_width=True):
                                        tx_result = pipeline.transfer_to_secondary(
                                            patient_id=patient["patient_id"],
                                            from_resource_id=res_id,
                                            to_unit=sec_dest,
                                        )
                                        if tx_result.get("new_resource_id"):
                                            st.session_state["toast_msg"] = (
                                                f"Patient #{patient['patient_id']} ({patient['name']}) "
                                                f"transféré avec succès vers {tx_result['new_resource_id']} !"
                                            )
                                            if tx_result.get("auto_admitted"):
                                                adm = tx_result["auto_admitted"]
                                                st.session_state["auto_admit_msg"] = (
                                                    f"Admission Auto : Patient #{adm['patient_id']} ({adm.get('name')}, "
                                                    f"Priorité {adm.get('triage_priority')}) admis dans le lit libéré {res_id} !"
                                                )
                                        else:
                                            st.session_state["err_msg"] = f"L'unité aval {sec_dest} est saturée ! Transfert impossible."
                                        st.rerun()

                                # Manual Discharge Button
                                if st.button("Libérer 🚪", key=f"btn_rel_{res_id}", use_container_width=True):
                                    rel_result = pipeline.manual_override_discharge(res_id)
                                    st.session_state["toast_msg"] = f"Lit {res_id} libéré (Patient #{patient['patient_id']} déchargé)."
                                    if rel_result.get("auto_admitted"):
                                        adm = rel_result["auto_admitted"]
                                        st.session_state["auto_admit_msg"] = (
                                            f"Admission Auto : Patient #{adm['patient_id']} ({adm.get('name')}, "
                                            f"Priorité {adm.get('triage_priority')}) admis dans le lit libéré {res_id} !"
                                        )
                                    st.rerun()
                            else:
                                st.markdown(
                                    f"""
                                    <div class="bed-card-available">
                                        <div style="font-weight: 700; color: #475569;">{res_id}</div>
                                        <div style="font-size: 0.8rem; color: #10b981; font-weight: 600; margin-top: 4px;">● Disponible</div>
                                    </div>
                                    """,
                                    unsafe_allow_html=True,
                                )

    # -------------------------------------------------------------------
    # TAB 2: Patient Registration Form
    # -------------------------------------------------------------------
    with tab_reg:
        st.markdown(
            """
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 1.25rem; margin-bottom: 1rem;">
                <div style="font-size: 1.15rem; font-weight: 700; color: #0f172a;">📋 Fiche d'Admission & Triage d'Urgence</div>
                <div style="font-size: 0.85rem; color: #64748b;">La validation déclenche instantanément la chaîne d'agents : TriageAgent ➔ ClinicalRoutingAgent ➔ ResourceAllocationAgent</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.form("clinical_registration_form"):
            r_col1, r_col2 = st.columns(2)
            with r_col1:
                p_name = st.text_input("Nom & Prénom du Patient", value="Jean Dupont", placeholder="Ex: Marie Martin")
                p_age = st.number_input("Âge (années)", min_value=1, max_value=120, value=58)
            with r_col2:
                p_sev = st.selectbox(
                    "Niveau de Gravité Initial (Code ESI 1 à 5)",
                    options=[1, 2, 3, 4, 5],
                    format_func=lambda x: SEVERITY_LABELS[x],
                    index=1,
                )
                p_complaint = st.text_area(
                    "Motif Principal de Consultation / Symptômes",
                    value="Douleur rétro-sternale constrictive irradiant au bras gauche depuis 45 min",
                    placeholder="Détails cliniques, constantes, plaintes...",
                )

            submit = st.form_submit_button("⚡ Valider l'Admission & Activer les Agents IA", use_container_width=True)

        if submit:
            with st.spinner("Les agents analysent le profil clinique et l'état en temps réel du service..."):
                outcome = pipeline.register_and_process({
                    "name": p_name,
                    "age": p_age,
                    "chief_complaint": p_complaint,
                    "severity": p_sev,
                })

            if outcome.get("capacity_alert"):
                st.session_state["err_msg"] = (
                    f"🚨 ALERTE CAPACITÉ : L'unité {outcome['allocation']['destination']} est saturée ! "
                    f"Le patient #{outcome['patient_id']} ({outcome['name']}) a été placé en file d'attente prioritaire (Priorité {outcome['priority']}). "
                    f"Il sera automatiquement admis dès qu'un lit se libère."
                )
            else:
                st.session_state["toast_msg"] = (
                    f"Patient #{outcome['patient_id']} ({outcome['name']}) admis directement dans le lit "
                    f"{outcome['assigned_resource_id']} (Priorité {outcome['priority']})."
                )

            st.rerun()

    # -------------------------------------------------------------------
    # TAB 3: Agent Audit Trail & Reasoning
    # -------------------------------------------------------------------
    with tab_audit:
        st.markdown(
            """
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 1.25rem; margin-bottom: 1rem;">
                <div style="font-size: 1.15rem; font-weight: 700; color: #0f172a;">📜 Journal d'Audit & Justifications Cliniques des Agents</div>
                <div style="font-size: 0.85rem; color: #64748b;">Traçabilité temps réel de chaque calcul de priorité, choix d'orientation, allocation de ressource et admission automatique</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        decisions = db.get_recent_decisions(limit=50)
        if not decisions:
            st.info("Aucune décision enregistrée dans la base pour le moment.")
        else:
            records = []
            for d in decisions:
                records.append({
                    "Horodatage": d["timestamp"],
                    "Patient": f"#{d['patient_id']} {d.get('patient_name') or ''}",
                    "Phase": d["decision_type"].upper(),
                    "Décision": d["decision_value"],
                    "Origine": d["source"],
                    "Justification / Rationale": d["reasoning"],
                })
            df = pd.DataFrame(records)
            st.dataframe(df, use_container_width=True)


def _seed_demo_patients(pipeline: LiveOperationalPipeline) -> None:
    """Seed sample patients into the live database for demonstration."""
    sample_patients = [
        {"name": "Robert Martin", "age": 72, "chief_complaint": "Choc cardiogénique avec instabilité hémodynamique", "severity": 1},
        {"name": "Claire Bernard", "age": 55, "chief_complaint": "Suspicion AVC ischémique aigu avec hémiparésie", "severity": 2},
        {"name": "Mohamed Benali", "age": 34, "chief_complaint": "Traumatisme crânien léger avec céphalées", "severity": 3},
        {"name": "Sarah Petit", "age": 24, "chief_complaint": "Crise d'asthme aiguë modérée", "severity": 3},
        {"name": "Thomas Leroy", "age": 41, "chief_complaint": "Entorse grave de la cheville avec impotence fonctionnelle", "severity": 4},
        {"name": "Emma Roux", "age": 19, "chief_complaint": "Plaie superficielle de la main nécessitant suture", "severity": 5},
    ]
    for p in sample_patients:
        pipeline.register_and_process(p)
