import streamlit as st


def afficher_hero_hermes(mode_label: str = "Local", nb_fichiers: int = 0, style_reponse: str = "Normal") -> None:
    st.markdown(
        f"""
        <div class="hermes-hero-box">
            <div class="hermes-orb-3d"></div>
            <div class="hermes-orb-3d" aria-hidden="true"></div>
            <h1 class="hermes-hero-title">Salut, qu'est-ce qu'on fait ?</h1>
            <div class="hermes-hero-sub">
                Pose une question, cherche sur le Web, explore tes documents ou crée un fichier.
            </div>
            <div class="hermes-pills-row">
                <span class="hermes-pill">✦ Mode {mode_label}</span>
                <span class="hermes-pill">📁 {nb_fichiers} fichiers repérés</span>
                <span class="hermes-pill">⚡ Réponses : {style_reponse}</span>
            </div>
        </div>
        <div class="hermes-glass-banner">
            ✦ Assistant personnel · <strong>Hermès IA v3.0</strong> — Glassmorphism &amp; Néon sombre actif
        </div>
        """,
        unsafe_allow_html=True,
    )


def afficher_cartes_idees(target_key: str = "prompt_suggestion") -> None:
    idees = [
        ("Expliquer un sujet", "Décortique un concept étape par étape.", "Explique-moi clairement et simplement : "),
        ("Résumer un document", "Synthèse claire et points clés.", "Résume les points essentiels de ce document ou texte : "),
        ("Réviser", "Fiches, méthode et vérification.", "Aide-moi à réviser et tester mes connaissances sur : "),
        ("Aide informatique", "Code, système, scripts et debug.", "Aide-moi à résoudre ce problème technique : "),
    ]
    cols = st.columns(2)
    for idx, (titre, desc, prefixe) in enumerate(idees):
        with cols[idx % 2]:
            if st.button(f"✦ {titre} — {desc}", key=f"idee_v3_{idx}", use_container_width=True):
                st.session_state[target_key] = prefixe
                st.rerun()


def bouton_lecture_vocale_securise(texte: str, cle_unique: str) -> None:
    if not texte:
        return
    if st.button("🔊 Lire à haute voix", key=cle_unique):
        try:
            from outils_hermes import lire_texte_a_haute_voix
            ok, msg = lire_texte_a_haute_voix(texte)
            if ok:
                st.toast(msg)
            else:
                st.warning(msg)
        except Exception as exc:
            st.warning(f"Lecture vocale indisponible : {exc}")
