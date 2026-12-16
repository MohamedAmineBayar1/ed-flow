# Evidence notes for the ED redesign (verified 2026-12-16)

Primary documents were downloaded and extracted to text during research (originals at the URLs below). Items marked "verified" were checked by reading the source text or page image directly.

## ED organisation, triage, units

- **FRENCH triage, levels 1, 2, 3A, 3B, 4, 5, target times, placement, expected admission** — SFMU/CSU Référentiel IOA 2020, Tableau 1, p.40. Verified from the page image. "Tri M" is the a priori median level per complaint, adjusted by modulators (same page).
- **FRENCH grid by presenting complaint** — SFMU FRENCH Triage V1.1, June 2018 (verified).
- **UHCD**: stays under 24 h; not a critical-care unit — UHCD guide 2024 (verified, lines quoting "moins de 24 heures" and "n'est pas une unité de soins critiques"). Sizing 3–5 beds per 10,000 annual visits — organisation guide / UHCD referential.
- **USR = Unité de Surveillance Rapprochée**, for the most severe patients; SAUV → USR path — Jouini et al., Charles Nicolle Tunis, PAMJ 2019: https://pmc.ncbi.nlm.nih.gov/articles/PMC6814904/ (verified quote). Monastir: https://www.urgencemonastir.com/fr/page/organisation
- **SAUV** role and admission — SFAR/SFMU SAUV recommendations.
- **Fast track (circuit court)**, technical vs non-technical — guide on organisation of emergency structures, p.40–41.
- **Severity mix and admission by level** — CH Vienne 2016 (n = 23,734): L1 0.27%, L2 4.44%, L3 39.36%, L4 48.53%, L5 7.37%.
- **UHCD median stay 11 h 55; 9% of ED patients to UHCD; ~1 in 6 hospitalised** — DREES Études et Résultats 1372 (2023).
- **Tunisian timings** — Sousse (wait for doctor 14 ± 18 min, lab 59 min, X-ray 20, ultrasound 86, CT 118, observation unit 201 min); Charles Nicolle RFGI 2022 (stay 42 min without tests to 3 h 07 with lab + imaging; C4 = 63%).
- **Arrivals by period, Grand Tunis** — Ben Gobrane et al., EMHJ 2012: https://www.emro.who.int/emhj-volume-18-2012/issue-1/article-8.html
- **Capacities**: Monastir 7 boxes, 3 resuscitation, 6 close-monitoring, 8 short-stay beds; La Rabta: http://www.chularabta.tn/les-urgences/ ; La Rabta simulation: https://pmc.ncbi.nlm.nih.gov/articles/PMC11217955/
- **Payment**: 2025 Tunisian presidential directive against upfront payment for emergencies (press report): https://allafrica.com/stories/202508220221.html
- No source found for: "DESK", SAUV duration, a 24-point hourly arrival curve, Tunisian per-level mix, LWBS patience.

## Flow interventions and AI

- **Fast track, team triage**: Oredsson et al. 2011 systematic review: https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3152510/ ; CJEM throughput review: https://www.cambridge.org/core/product/AB1FA3D762D2FE9A771840AB84526ACC/core-reader
- **Triage-area interventions −21.87 min LOS (95% CI −28.35; −15.38); POCT −41.98 min** — Devia Jaramillo et al., BMC Emerg Med 2025, DOI 10.1186/s12873-024-01163-y (verified via search snippet).
- **Accumulating priority queue** — Stanford, Taylor & Ziedins, Queueing Systems 77 (2014), DOI 10.1007/s11134-013-9382-6 (verified).
- **Multi-agent orchestration, Lille University Hospital, −28.12% waiting time in simulation on real data** — https://ideas.repec.org/p/hal/journl/hal-05210456.html (verified; author name spelling varies between listings).
- **LLM multi-agent triage** — TriageAgent, Findings of EMNLP 2024: https://aclanthology.org/2024.findings-emnlp.329.pdf
- **Rejected**: an "ED-Triage-Agent (LangGraph, IJMI 2026)" citation from one research run could not be found; not used.
- Full-capacity protocols, dynamic bed assignment, scenario parameterisation (MCI waves of +10/+20 severe, surge ×1.25–1.5, staff −20–30%, imaging delays ×3, bed block −50–80%) come from a research summary whose individual citations were not all verified; treat as weaker evidence.
