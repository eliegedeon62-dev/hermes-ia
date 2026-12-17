# -*- coding: utf-8 -*-
"""app.py : interface Streamlit d'Hermès IA (modulaire)."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re

from PIL import Image
import streamlit as st
from ui_hermes_v3 import afficher_hero_hermes, afficher_cartes_idees, bouton_lecture_vocale_securise


from hermes_extras import (
    MODES_ETUDE,
    consigne_mode,
    exporter_conversation_markdown,
    extraire_texte_bureautique,
)
from llm_engine import (
    MODELE_CLOUD,
    MODELE_EMBED,
    MODELE_LOCAL,
    PERSONA_HERMES,
    generer_avec_secours,
    generer_texte_cloud,
    generer_texte_local,
    liberer_memoire_ollama,
    obtenir_embedding_local,
    rechercher_passages_semantiques,
)
from outils_hermes import (
    analyser_et_executer_action_cloud,
    detecter_et_memoriser_discret,
    enregistrer_memoire_regle,
    executer_outil_cloud,
    extraire_texte_fichier_autonome,
    init_memoire_table,
    recuperer_memoire_active,
    renommer_fichier_securise,
    trouver_fichiers_sur_pc,
)
from rag_store import (
    DB_PATH,
    charger_conversation_par_id,
    construire_contexte_rapide_pdf,
    dossiers_surveilles,
    effacer_toutes_conversations,
    extraire_texte_pdf_pages,
    indexer_pdf_sqlite,
    init_db,
    lister_conversations,
    ouvrir_fichier_systeme,
    sauvegarder_conversation,
    scanner_fichiers_rapide,
    supprimer_conversation,
    verifier_et_formater_reponse_pdf,
)

def _est_environnement_cloud() -> bool:
    if os.name != "nt" or Path("/mount/src").exists():
        return True
    if os.environ.get("STREAMLIT_SHARING_MODE") or os.environ.get("STREAMLIT_RUNTIME_ENV") == "cloud":
        return True
    try:
        if "GEMINI_API_KEY" in st.secrets and str(st.secrets["GEMINI_API_KEY"]).strip():
            return True
    except Exception:
        pass
    return False


EST_CLOUD = _est_environnement_cloud()


def _obtenir_cle_api_serveur() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and str(st.secrets["GEMINI_API_KEY"]).strip():
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return str(os.environ.get("GEMINI_API_KEY", "") or "").strip()

CONFIG_PATH = Path(r"C:\AgentIA\config_hermes.json")
MESSAGE_ACCUEIL = "Bonjour, je suis Hermes. Comment puis-je t'aider aujourd'hui ?"
EXTENSIONS_IMG = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
APP_VERSION = "1.0"


def _chemin_config_actif() -> Path:
    if not EST_CLOUD:
        return CONFIG_PATH
    import tempfile
    return Path(tempfile.gettempdir()) / "hermes_config_session.json"


def charger_config() -> dict:
    cfg_p = _chemin_config_actif()
    if cfg_p.exists():
        try:
            return json.loads(cfg_p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def sauvegarder_config(cfg: dict) -> None:
    try:
        cfg_p = _chemin_config_actif()
        cfg_p.parent.mkdir(parents=True, exist_ok=True)
        cfg_p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def lire_presse_papier_windows() -> str:
    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        contenu = root.clipboard_get()
        root.destroy()
        return str(contenu or "").strip()
    except Exception:
        return ""


def _consigne_lecture_claire() -> str:
    return (
        "Rédige la réponse en texte clair, fluide et naturel en français pour une lecture humaine facile. "
        "N'affiche pas de commandes terminal, ni de raccourcis clavier / touches à exécuter, ni de blocs de code "
        "sauf si l'utilisateur le demande explicitement."
    )


def _nettoyer_pour_lecture_humaine(texte: str) -> str:
    if not texte:
        return texte
    # Remove fenced code blocks ```...```
    cleaned = re.sub(r"```[\s\S]*?```", "", texte)
    # Remove inline backticks around commands/keys like `cat ...`, `grep ...`, `Ctrl + D`, `echo ...`
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    # Clean up multiple blank lines
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def construire_historique(messages: list[dict], max_msgs: int = 6, max_chars: int = 1600) -> str:
    prec = [m for m in messages[:-1] if m.get("content") and m.get("content") != MESSAGE_ACCUEIL]
    lignes = []
    for m in prec[-max_msgs:]:
        est_user = m.get("role") == "user"
        txt = " ".join(str(m["content"]).split())
        txt = txt[:260] if est_user else txt[:380]
        lignes.append(("Utilisateur : " if est_user else "Assistant : ") + txt)
    return "\n".join(lignes)[-max_chars:]


def _hermes_scroll_bas() -> None:
    st.markdown(
        """
        <div id="hermes-bas-chat" style="height:125px;"></div>
        <script>
        (function() {
            function faireDefiler() {
                try {
                    var docs = [document];
                    if (window.parent && window.parent.document && window.parent.document !== document) {
                        docs.push(window.parent.document);
                    }
                    for (var dIdx = 0; dIdx < docs.length; dIdx++) {
                        var doc = docs[dIdx];
                        var msgs = doc.querySelectorAll('[data-testid="stChatMessage"]');
                        if (msgs && msgs.length > 0) {
                            var dernier = msgs[msgs.length - 1];
                            dernier.style.scrollMarginBottom = '140px';
                            dernier.scrollIntoView({ behavior: 'auto', block: 'end' });
                        }
                        var ancres = doc.querySelectorAll('#hermes-bas-chat');
                        for (var aIdx = 0; aIdx < ancres.length; aIdx++) {
                            ancres[aIdx].scrollIntoView({ behavior: 'auto', block: 'end' });
                        }
                        var candidats = doc.querySelectorAll(
                            '[data-testid="stAppViewContainer"], [data-testid="stAppScrollContainer"], [data-testid="stMain"], section.main, [data-testid="stMainBlockContainer"], .main'
                        );
                        for (var i = 0; i < candidats.length; i++) {
                            var el = candidats[i];
                            if (el.scrollHeight > el.clientHeight) {
                                el.scrollTop = el.scrollHeight;
                            }
                        }
                        var tous = doc.querySelectorAll('div, section, main');
                        for (var j = 0; j < tous.length; j++) {
                            var node = tous[j];
                            var style = doc.defaultView ? doc.defaultView.getComputedStyle(node) : null;
                            var overflowY = style ? style.overflowY : '';
                            if ((overflowY === 'auto' || overflowY === 'scroll') && node.scrollHeight > node.clientHeight + 40) {
                                node.scrollTop = node.scrollHeight;
                            }
                        }
                        if (doc.scrollingElement) {
                            doc.scrollingElement.scrollTop = doc.scrollingElement.scrollHeight;
                        }
                    }
                    if (window.parent && window.parent.scrollTo) {
                        window.parent.scrollTo(0, 999999);
                    }
                    if (window.scrollTo) {
                        window.scrollTo(0, 999999);
                    }
                } catch (e) {}
            }
            faireDefiler();
            requestAnimationFrame(faireDefiler);
            setTimeout(faireDefiler, 100);
            setTimeout(faireDefiler, 300);
            setTimeout(faireDefiler, 700);
        })();
        </script>
        """,
        unsafe_allow_html=True,
    )

st.set_page_config(
    page_icon="hermes.ico",
    page_title="Hermes IA",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- BARRE DISCUSSION FIXE ET DEFILEMENT ---
st.markdown(
    '''
    <style>
    .block-container,
    section.main .block-container,
    [data-testid="stMainBlockContainer"] {
        padding-bottom: 6rem !important;
    }
    [data-testid="stBottom"],
    [data-testid="stBottom"] > div,
    [data-testid="stChatInput"],
    .stChatInput {
        position: relative !important;
        bottom: auto !important;
        left: auto !important;
        right: auto !important;
        width: 100% !important;
        max-width: 920px !important;
        margin-left: auto !important;
        margin-right: auto !important;
        z-index: 50 !important;
    }
    [data-testid="stChatInput"] > div,
    .stChatInput > div {
        border-radius: 14px !important;
    }
    </style>
    ''',
    unsafe_allow_html=True,
)
# --- FIN BARRE DISCUSSION FIXE ---

if "hermes_theme_mode" not in st.session_state:
    st.session_state["hermes_theme_mode"] = "Clair"

with st.sidebar:
    st.session_state["hermes_theme_mode"] = st.radio(
        "Apparence",
        options=["Clair", "Sombre"],
        index=0 if st.session_state["hermes_theme_mode"] == "Clair" else 1,
        horizontal=True,
        key="hermes_theme_radio",
    )

_mode_actif = st.session_state.get("hermes_theme_mode", "Clair")
_fichier_css = Path(__file__).resolve().parent / (
    "theme_clair.css" if _mode_actif == "Clair" else "theme_sombre.css"
)
if _fichier_css.exists():
    st.markdown(f"<style>{_fichier_css.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

st.markdown(
    """
    <style>
    .block-container { max-width: 960px; padding-top: 1.4rem; padding-bottom: 10rem; }
    .hermes-header {
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 10px;
        padding: 1.1rem 1.3rem;
        margin-bottom: 1rem;
    }
    .hermes-header h1 { font-size: 1.5rem; margin: 0 0 0.3rem 0; }
    .hermes-header p { margin: 0; opacity: 0.8; font-size: 1rem; }
    .stButton > button[kind="primary"] {
        background-color: #238636;
        border-color: #238636;
        color: white;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

def _initialiser_base_securisee():
    try:
        c = init_db(DB_PATH)
        init_memoire_table(c)
        return c
    except Exception:
        import tempfile
        fallback_db = str(Path(tempfile.gettempdir()) / "hermes_cloud_temp.sqlite")
        c = init_db(fallback_db)
        try:
            init_memoire_table(c)
        except Exception:
            pass
        return c


conn_db = _initialiser_base_securisee()

cfg_utilisateur = charger_config()

if "conv_id" not in st.session_state:
    st.session_state.conv_id = None
if "forcer_nouvelle_conv" not in st.session_state:
    st.session_state.forcer_nouvelle_conv = False

if "messages" not in st.session_state:
    historique_init = lister_conversations(conn_db, limite=1)
    if historique_init:
        dernier_id, _, _ = historique_init[0]
        msgs_charges = charger_conversation_par_id(conn_db, dernier_id)
        if msgs_charges:
            st.session_state.conv_id = dernier_id
            st.session_state.messages = msgs_charges
        else:
            st.session_state.messages = [{"role": "assistant", "content": MESSAGE_ACCUEIL}]
    else:
        st.session_state.messages = [{"role": "assistant", "content": MESSAGE_ACCUEIL}]

if "resumes_session" not in st.session_state:
    st.session_state.resumes_session = {}

if "scan_token" not in st.session_state:
    st.session_state.scan_token = 0


@st.cache_data(show_spinner=False)
def charger_index_fichiers(token: int) -> list[str]:
    if EST_CLOUD:
        return []
    try:
        return scanner_fichiers_rapide()
    except Exception:
        return []


fichiers_trouves = charger_index_fichiers(st.session_state.scan_token)
mapping_noms: dict[str, str] = {}
for chemin_str in fichiers_trouves:
    nom_f = Path(chemin_str).name
    if nom_f not in mapping_noms:
        mapping_noms[nom_f] = chemin_str

noms_disponibles = sorted(mapping_noms.keys())
pdfs_disponibles = [n for n in noms_disponibles if Path(n).suffix.lower() == ".pdf"]
photos_disponibles = [n for n in noms_disponibles if Path(n).suffix.lower() in EXTENSIONS_IMG]

with st.sidebar:
    st.markdown(f"## Hermes IA `v{APP_VERSION}`")
    st.caption("Assistant local pour ton PC")

    if st.button("Nouvelle conversation", use_container_width=True):
        st.session_state.conv_id = None
        st.session_state.forcer_nouvelle_conv = True
        st.session_state.messages = [{"role": "assistant", "content": MESSAGE_ACCUEIL}]
        if "select_conv_recente" in st.session_state:
            del st.session_state["select_conv_recente"]
        st.rerun()

    convs_dispo = lister_conversations(conn_db, limite=12)
    if convs_dispo:
        options_conv = {f"{titre} ({maj[:10]})": cid for cid, titre, maj in convs_dispo}
        labels_conv = list(options_conv.keys())
        index_courant = 0
        for idx, cid in enumerate(options_conv.values()):
            if cid == st.session_state.conv_id:
                index_courant = idx
                break
        choix_conv = st.selectbox("Conversations récentes", labels_conv, index=index_courant)
        cid_choisi = options_conv[choix_conv]
        if not st.session_state.get("forcer_nouvelle_conv") and cid_choisi != st.session_state.conv_id:
            msgs_c = charger_conversation_par_id(conn_db, cid_choisi)
            if msgs_c:
                st.session_state.conv_id = cid_choisi
                st.session_state.messages = msgs_c
                st.rerun()

        col_suppr1, col_suppr2 = st.columns(2)
        with col_suppr1:
            if st.button("Effacer conv.", use_container_width=True, key="btn_suppr_conv_courante"):
                cible_suppr = st.session_state.conv_id or cid_choisi
                if cible_suppr:
                    supprimer_conversation(conn_db, int(cible_suppr))
                st.session_state.conv_id = None
                st.session_state.forcer_nouvelle_conv = True
                st.session_state.messages = [{"role": "assistant", "content": MESSAGE_ACCUEIL}]
                if "select_conv_recente" in st.session_state:
                    del st.session_state["select_conv_recente"]
                st.rerun()
        with col_suppr2:
            if st.button("Tout effacer", use_container_width=True, key="btn_suppr_toutes_convs"):
                st.session_state["confirmer_effacer_tout"] = True

        if st.session_state.get("confirmer_effacer_tout"):
            st.warning("Supprimer définitivement toutes les conversations ?")
            c_ok, c_no = st.columns(2)
            with c_ok:
                if st.button("Confirmer", use_container_width=True, type="primary", key="btn_conf_tout"):
                    effacer_toutes_conversations(conn_db)
                    st.session_state["confirmer_effacer_tout"] = False
                    st.session_state.conv_id = None
                    st.session_state.forcer_nouvelle_conv = True
                    st.session_state.messages = [{"role": "assistant", "content": MESSAGE_ACCUEIL}]
                    if "select_conv_recente" in st.session_state:
                        del st.session_state["select_conv_recente"]
                    st.rerun()
            with c_no:
                if st.button("Annuler", use_container_width=True, key="btn_annul_tout"):
                    st.session_state["confirmer_effacer_tout"] = False
                    st.rerun()

    st.divider()

    cle_serveur = _obtenir_cle_api_serveur()
    if EST_CLOUD:
        utiliser_cloud = True
        autoriser_cloud = True
        cle_api_saisie = cle_serveur or cfg_utilisateur.get("gemini_api_key", "")
        st.info("Mode Cloud actif (accès partagé sans saisie de clé API).")
    else:
        mode_choisi = st.radio(
            "Mode de fonctionnement",
            ["Local (Hors ligne - Ollama)", "Cloud (Consentement requis)"],
        )
        utiliser_cloud = mode_choisi.startswith("Cloud")
        autoriser_cloud = True
        cle_api_saisie = cle_serveur or cfg_utilisateur.get("gemini_api_key", "")

        if utiliser_cloud:
            autoriser_cloud = st.checkbox("Autoriser l'envoi du texte extrait vers le Cloud", value=True)
            if not cle_serveur:
                nouvelle_cle = st.text_input(
                    "Clé API Gemini personnelle",
                    value=cle_api_saisie,
                    type="password",
                    placeholder="AIza...",
                )
                if nouvelle_cle != cle_api_saisie:
                    cfg_utilisateur["gemini_api_key"] = nouvelle_cle.strip()
                    sauvegarder_config(cfg_utilisateur)
                    cle_api_saisie = nouvelle_cle.strip()

    autoriser_actions = st.checkbox("Autoriser les actions sur les fichiers", value=True)

    st.divider()
    mode_etude = st.selectbox("Mode de réponse", list(MODES_ETUDE.keys()), key="mode_etude_sel")
    fichier_image = st.file_uploader(
        "Image à analyser (optionnel)", type=["png", "jpg", "jpeg", "webp"], key="upload_img_chat"
    )
    image_pil_active = None
    if fichier_image is not None:
        try:
            image_pil_active = Image.open(fichier_image)
            st.image(image_pil_active, caption="Image jointe à tes messages")
        except Exception as exc:
            st.warning(f"Image illisible : {exc}")

    st.download_button(
        "Exporter la conversation (.md)",
        data=exporter_conversation_markdown(st.session_state.messages),
        file_name="conversation_hermes.md",
        mime="text/markdown",
        use_container_width=True,
    )

    if not EST_CLOUD:
        st.divider()
        with st.expander("Accès actif et dossiers", expanded=False):
            st.caption(f"Périmètre actif ({len(fichiers_trouves)} fichiers)")
            for d in dossiers_surveilles():
                libelle = (
                    "Bureau"
                    if d.name.lower() == "desktop"
                    else (
                        "Images"
                        if d.name.lower() == "pictures"
                        else ("Téléchargements" if d.name.lower() == "downloads" else d.name)
                    )
                )
                st.write(f"- {libelle}")

        if st.button("Actualiser l'index", use_container_width=True):
            st.session_state.scan_token += 1
            charger_index_fichiers.clear()
            st.rerun()

    if not utiliser_cloud and st.button("Libérer mémoire Ollama", use_container_width=True):
        try:
            st.success(liberer_memoire_ollama(MODELE_LOCAL))
        except Exception as exc:
            st.error(f"Impossible de libérer Ollama : {exc}")

    if st.button("Annuler la dernière action", use_container_width=True):
        if not autoriser_actions:
            st.warning("Active d'abord l'autorisation des actions sur les fichiers.")
        else:
            last = conn_db.execute(
                "SELECT id, action, source_path, dest_path FROM journal_actions ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not last:
                st.info("Aucune action enregistrée à annuler.")
            else:
                act_id, act_nom, src_p, dst_p = last
                try:
                    if act_nom == "deplacer" and src_p and dst_p and Path(dst_p).exists() and not Path(src_p).exists():
                        os.replace(dst_p, src_p)
                        conn_db.execute("DELETE FROM journal_actions WHERE id = ?", (act_id,))
                        conn_db.commit()
                        st.session_state.scan_token += 1
                        charger_index_fichiers.clear()
                        st.success(f"Déplacement annulé pour {Path(src_p).name}.")
                    else:
                        st.info("Action non réversible automatiquement.")
                except Exception as exc:
                    st.error(f"Impossible d'annuler : {exc}")

afficher_hero_hermes(mode_fonctionnement if "mode_fonctionnement" in locals() else "Local", len(noms_disponibles) if "noms_disponibles" in locals() else 0, mode_reponse if "mode_reponse" in locals() else "Normal")

if st.session_state.conv_id:
    row_date = conn_db.execute(
        "SELECT date_maj FROM conversations WHERE id = ?", (st.session_state.conv_id,)
    ).fetchone()
    if row_date and row_date[0]:
        try:
            ecart_jours = (datetime.now() - datetime.fromisoformat(row_date[0])).total_seconds() / 86400.0
            if ecart_jours >= 2.0:
                st.caption(f"Dernière activité sur cette conversation il y a {int(ecart_jours)} jour(s).")
        except Exception:
            pass

with st.expander("Presse-papier rapide", expanded=False):
    action_clip = st.selectbox(
        "Action sur le texte copié", ["Résumer", "Traduire en français", "Expliquer simplement"]
    )
    if st.button("Analyser le presse-papier"):
        texte_clip = lire_presse_papier_windows()
        if not texte_clip:
            st.warning("Le presse-papier est vide ou ne contient pas de texte.")
        else:
            consigne = {
                "Résumer": "Résume brièvement et clairement ce texte en français :",
                "Traduire en français": "Traduis ce texte en français naturel :",
                "Expliquer simplement": "Explique ce texte de façon simple et claire en français :",
            }[action_clip]
            prompt_clip = f"{consigne}\n\n{texte_clip[:3500]}"
            try:
                with st.spinner("Analyse du presse-papier..."):
                    rep_clip = (
                        generer_texte_cloud(prompt_clip, cle_api_saisie, MODELE_CLOUD)
                        if (utiliser_cloud and autoriser_cloud)
                        else generer_texte_local(prompt_clip, MODELE_LOCAL)
                    )
                st.session_state.messages.append({"role": "user", "content": f"[Presse-papier – {action_clip}]"})
                st.session_state.messages.append({"role": "assistant", "content": rep_clip})
                st.session_state.conv_id = sauvegarder_conversation(
                    conn_db, st.session_state.conv_id, st.session_state.messages
                )
                st.rerun()
            except Exception as exc:
                st.error(f"Erreur presse-papier : {exc}")

filtre_nom = st.text_input(
    "Rechercher un fichier ou document par nom",
    placeholder="Ex : cours analyse, facture, TP bash, photo...",
)

noms_filtres = (
    [n for n in noms_disponibles if filtre_nom.strip().lower() in n.lower()]
    if filtre_nom.strip()
    else noms_disponibles
)

onglet_assistant, onglet_docs, onglet_orga, onglet_diag = st.tabs(
    ["Assistant", "Documents & RAG", "Organisation & Photos", "Diagnostic"]
)

with onglet_assistant:
    _msgs_aff = st.session_state.messages
    for _idx_m, msg in enumerate(_msgs_aff):
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("role") == "assistant" and not EST_CLOUD:
                try:
                    bouton_lecture_vocale_securise(msg.get("content", ""), f"tts_v3_{id(msg)}")
                except Exception:
                    pass
    _hermes_scroll_bas()
    invite = st.chat_input("Écris ta demande à Hermes IA...")
    if invite:
        st.session_state.messages.append({"role": "user", "content": invite})
        with st.chat_message("user"):
            st.markdown(invite)
        try:
            with st.spinner("Hermes IA réfléchit..."):
                msg_low = invite.lower().strip()
                declenche_comptage_theme = any(
                    k in msg_low
                    for k in [
                        "combien de fichier", "combien de document", "combien de pdf",
                        "quels fichiers traitent", "quels documents traitent", "quels pdf traitent",
                        "fichiers qui parlent", "documents qui parlent", "pdf qui parlent",
                        "fichiers sur ", "documents sur ", "pdf sur ",
                    ]
                )
                if declenche_comptage_theme:
                    mots_stop_th = {
                        "combien", "fichiers", "fichier", "documents", "document", "pdfs", "pdf",
                        "traite", "traitent", "parle", "parlent", "qui", "que", "quoi", "quel",
                        "quelle", "quels", "quelles", "sur", "dans", "avec", "pour", "des", "les",
                        "une", "est", "sont", "optique", "geometrique", "géométrique",
                    }
                    mots_th = [
                        w for w in re.findall(r"[\wÀ-ÿ_-]{3,}", msg_low)
                        if w not in mots_stop_th
                    ]
                    if "optique" in msg_low and "optique" not in mots_th:
                        mots_th.append("optique")
                    if ("géométrique" in msg_low or "geometrique" in msg_low) and "géométrique" not in mots_th:
                        mots_th.append("géométrique")

                    try:
                        rows_th = conn_db.execute("SELECT fichier_nom, contenu FROM chunks_pdf").fetchall()
                        texte_chunks_th: dict[str, str] = {}
                        for fn_th, ct_th in rows_th:
                            k_th = str(fn_th)
                            texte_chunks_th[k_th] = (texte_chunks_th.get(k_th, "") + " " + (ct_th or "")).lower()
                    except Exception:
                        texte_chunks_th = {}

                    trouves_th = []
                    for nom_f in list(dict.fromkeys(noms_disponibles)):
                        chemin_f = mapping_noms.get(nom_f, "")
                        p_obj = Path(chemin_f) if chemin_f else Path(nom_f)
                        dossier_parent = p_obj.parent.name if str(p_obj.parent) not in ("", ".") else "racine"
                        corps_rech = f"{nom_f} {dossier_parent} {texte_chunks_th.get(nom_f, '')}".lower()

                        match_ok = bool(mots_th) and any(mt in corps_rech for mt in mots_th)
                        if not match_ok and mots_th and p_obj.suffix.lower() == ".pdf" and chemin_f:
                            try:
                                ext_th, _ = construire_contexte_rapide_pdf(chemin_f, 1, 5, 3500)
                                if ext_th and any(mt in ext_th.lower() for mt in mots_th):
                                    match_ok = True
                            except Exception:
                                pass

                        if match_ok:
                            trouves_th.append((nom_f, p_obj.suffix.lower() or "sans ext", dossier_parent))

                    if trouves_th:
                        lignes_th = [
                            f"{i}. **{nf}** (`{ex}`, dossier : `{dp}`)"
                            for i, (nf, ex, dp) in enumerate(trouves_th[:50], start=1)
                        ]
                        reponse = (
                            f"J'ai trouvé **{len(trouves_th)}** fichier(s) correspondant à ta recherche :\n\n"
                            + "\n".join(lignes_th)
                        )
                    else:
                        reponse = "Je n'ai trouvé aucun fichier correspondant à ce thème dans les dossiers surveillés actuellement."
                    st.session_state.messages.append({"role": "assistant", "content": reponse})
                    st.session_state.conv_id = sauvegarder_conversation(
                        conn_db, st.session_state.conv_id, st.session_state.messages
                    )
                    st.rerun()

                mots_liste = [
                    "liste des documents", "liste moi", "liste tous", "liste tout", "trouve les documents",
                    "donne moi la liste", "donne-moi la liste", "donne moi les documents",
                    "donne-moi les documents", "quels sont les documents", "quels documents", "quels pdf",
                    "liste des pdf", "documents à ta disposition", "documents a ta disposition",
                    "tes documents", "tous les documents", "tous les fichiers", "uniquement les",
                    "seulement les", "que les fichiers", "que les documents", "fichiers pdf", "documents sur",
                ]
                if any(m in msg_low for m in mots_liste):
                    ext_map = {
                        "pdf": {".pdf"},
                        "pdfs": {".pdf"},
                        "word": {".doc", ".docx"},
                        "texte": {".txt", ".md", ".rtf"},
                        "textes": {".txt", ".md", ".rtf"},
                        "excel": {".xls", ".xlsx", ".csv"},
                        "powerpoint": {".ppt", ".pptx"},
                        "image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
                        "images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
                        "code": {".py", ".cpp", ".c", ".h", ".sh", ".js", ".ts", ".html", ".css", ".json"},
                    }
                    exts_cibles: set[str] = set()
                    for cle_ext, set_ext in ext_map.items():
                        if re.search(rf"\b{re.escape(cle_ext)}\b", msg_low):
                            exts_cibles |= set_ext
                    for m_ext in re.findall(
                        r"\.(pdf|docx?|txt|md|csv|xlsx?|pptx?|png|jpe?g|webp|py|c|cpp|sh|json)\b", msg_low
                    ):
                        exts_cibles.add("." + m_ext.lower())

                    mots_stop_filtre = {
                        "trouve", "trouver", "cherche", "chercher", "liste", "lister", "affiche", "afficher",
                        "montre", "montrer", "donne", "donner", "quels", "quelle", "quelles", "quel",
                        "documents", "document", "fichiers", "fichier", "cours", "lien", "avec", "pour",
                        "dans", "sur", "les", "des", "une", "est", "sont", "qui", "que", "quoi",
                        "par", "nature", "type", "veux", "voudrais", "disponibles", "disposition",
                        "pdf", "pdfs", "word", "texte", "textes", "excel", "powerpoint", "image", "images", "code",
                    }
                    mots_filtre = [w for w in re.findall(r"[\wÀ-ÿ_-]{3,}", msg_low) if w not in mots_stop_filtre]

                    try:
                        rows_idx = conn_db.execute(
                            "SELECT fichier_nom, COUNT(*) FROM chunks_pdf GROUP BY fichier_nom"
                        ).fetchall()
                        counts_idx = {str(fn): int(nb) for fn, nb in rows_idx}
                    except Exception:
                        counts_idx = {}

                    docs_bureautiques = {
                        ".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".xls", ".xlsx", ".csv", ".ppt", ".pptx"
                    }
                    base_liste = list(dict.fromkeys(noms_disponibles))
                    if not exts_cibles and not mots_filtre and not any(
                        x in msg_low for x in ["liste tout", "tous les fichiers"]
                    ):
                        filtres_doc = [
                            n for n in base_liste if Path(mapping_noms.get(n, n)).suffix.lower() in docs_bureautiques
                        ]
                        if filtres_doc:
                            base_liste = filtres_doc

                    candidats_ext = []
                    for nom_f in base_liste:
                        chemin_f = mapping_noms.get(nom_f, "")
                        p_obj = Path(chemin_f) if chemin_f else Path(nom_f)
                        ext_f = p_obj.suffix.lower()
                        dossier_parent = p_obj.parent.name if str(p_obj.parent) not in ("", ".") else "racine"
                        if exts_cibles and ext_f not in exts_cibles:
                            continue
                        candidats_ext.append((nom_f, p_obj, ext_f, dossier_parent))

                    resultats_filtres = [
                        item
                        for item in candidats_ext
                        if not mots_filtre or any(mf in f"{item[0]} {item[3]}".lower() for mf in mots_filtre)
                    ]

                    if mots_filtre:
                        try:
                            rows_txt = conn_db.execute("SELECT fichier_nom, contenu FROM chunks_pdf").fetchall()
                            contenu_par_fichier: dict[str, str] = {}
                            for fn_t, ct_t in rows_txt:
                                k_fn = str(fn_t)
                                contenu_par_fichier[k_fn] = (
                                    contenu_par_fichier.get(k_fn, "") + " " + (ct_t or "")
                                ).lower()
                        except Exception:
                            contenu_par_fichier = {}

                        resultats_contenu = []
                        for nom_f, p_obj, ext_f, dossier_parent in candidats_ext:
                            cible_texte = f"{nom_f} {dossier_parent} {contenu_par_fichier.get(nom_f, '')}".lower()
                            if any(mf in cible_texte for mf in mots_filtre):
                                resultats_contenu.append((nom_f, p_obj, ext_f, dossier_parent))

                        if not resultats_contenu:
                            for nom_f, p_obj, ext_f, dossier_parent in list(resultats_filtres)[:35]:
                                chemin_f = mapping_noms.get(nom_f, "")
                                if ext_f == ".pdf" and chemin_f:
                                    try:
                                        ext_rap, _ = construire_contexte_rapide_pdf(chemin_f, 1, 4, 3000)
                                        if ext_rap and any(mf in ext_rap.lower() for mf in mots_filtre):
                                            resultats_contenu.append((nom_f, p_obj, ext_f, dossier_parent))
                                    except Exception:
                                        pass

                        if resultats_contenu:
                            resultats_filtres = resultats_contenu

                    if resultats_filtres:
                        lignes_docs = []
                        for idx_num, (nom_f, p_obj, ext_f, dossier_parent) in enumerate(
                            resultats_filtres[:100], start=1
                        ):
                            try:
                                taille_ko = p_obj.stat().st_size / 1024
                                taille_str = (
                                    f"{taille_ko:.1f} Ko"
                                    if taille_ko < 1024
                                    else f"{taille_ko / 1024:.2f} Mo"
                                )
                            except Exception:
                                taille_str = "taille inconnue"
                            nb_ch = counts_idx.get(nom_f, 0)
                            etat_idx = f"indexé ({nb_ch} chunks)" if nb_ch > 0 else "non indexé"
                            ext_aff = ext_f if ext_f else "sans ext"
                            lignes_docs.append(
                                f"{idx_num}. **{nom_f}** (`{ext_aff}`, {taille_str}, dossier : `{dossier_parent}`, {etat_idx})"
                            )
                        tronque_note = (
                            f"\n\n*(Affichage limité aux 100 premiers sur {len(resultats_filtres)} correspondances.)*"
                            if len(resultats_filtres) > 100
                            else ""
                        )
                        reponse = (
                            f"Documents correspondants ({len(resultats_filtres)}) :\n\n"
                            + "\n".join(lignes_docs)
                            + tronque_note
                        )
                        st.session_state["derniere_liste_docs"] = [
                            (n_, str(p_)) for n_, p_, _e, _d in resultats_filtres[:100]
                        ]
                    else:
                        reponse = "Aucun document ne correspond à cette nature ou à ce filtre."
                        st.session_state["derniere_liste_docs"] = []
                    st.session_state.messages.append({"role": "assistant", "content": reponse})
                    st.session_state.conv_id = sauvegarder_conversation(
                        conn_db, st.session_state.conv_id, st.session_state.messages
                    )
                    st.rerun()

                resumes_dispo = st.session_state.get("resumes_session", {})
                limite_ctx = 12000 if (utiliser_cloud and autoriser_cloud) else 3200
                contexte_direct = ""
                pages_ref: list[int] = []
                source_brut_ref = ""

                doc_cible_liste = None
                m_idx_liste = re.search(
                    r"(?:document|fichier|pdf|element|élément|numero|numéro|ligne)?\s*\b([1-9][0-9]*)\s*(?:e|ème|eme|er)?\b",
                    msg_low,
                )
                if m_idx_liste and st.session_state.get("derniere_liste_docs"):
                    idx_1based = int(m_idx_liste.group(1))
                    liste_mem = st.session_state["derniere_liste_docs"]
                    if 1 <= idx_1based <= len(liste_mem):
                        doc_cible_liste = liste_mem[idx_1based - 1]

                if doc_cible_liste:
                    nom_sel, ch_sel = doc_cible_liste
                    p_sel = Path(ch_sel)
                    if p_sel.exists():
                        if p_sel.suffix.lower() == ".pdf":
                            pages_sel = extraire_texte_pdf_pages(str(p_sel), 1, 20, max_chars=limite_ctx)
                            pages_ref = [pg for pg, _ in pages_sel]
                            source_brut_ref = "\n\n".join(f"[Page {pg}] {tx}" for pg, tx in pages_sel)[:limite_ctx]
                        else:
                            try:
                                source_brut_ref = extraire_texte_bureautique(str(p_sel), limite_ctx)
                            except Exception:
                                source_brut_ref = ""
                        ext_propre = (
                            source_brut_ref
                            if source_brut_ref
                            else "[Contenu texte non extractible directement, fichier binaire ou volumineux]"
                        )
                        contexte_direct = (
                            f"Document sélectionné : {nom_sel}\n"
                            f"Chemin : {p_sel}\n"
                            f"Consigne : cite toujours le nom exact '{nom_sel}' dans ta réponse.\n"
                            f"Extrait : {ext_propre}"
                        )
                elif resumes_dispo:
                    dernier_doc, info_doc = next(reversed(resumes_dispo.items()))
                    source_brut_ref = info_doc.get("extrait", "")[:limite_ctx]
                    pages_ref = info_doc.get("pages", [])
                    contexte_direct = (
                        f"Document : {dernier_doc}\n"
                        f"Résumé : {info_doc.get('resume', '')[:1200]}\n"
                        f"Extrait : {source_brut_ref}"
                    )
                elif any(
                    k in invite.lower()
                    for k in [
                        "quels sont les documents", "donne moi les documents", "donne-moi les documents",
                        "liste des documents", "quels pdf", "liste des pdf",
                        "documents à ta disposition", "documents a ta disposition",
                    ]
                ):
                    if pdfs_disponibles:
                        liste_txt = "\n".join(f"- {nom_pdf}" for nom_pdf in pdfs_disponibles[:40])
                        reponse = (
                            f"Voici les documents PDF détectés ({len(pdfs_disponibles)}) :\n\n{liste_txt}\n\n"
                            "Précise le nom du document ou ta question pour que je cherche dedans."
                        )
                    elif noms_disponibles:
                        liste_txt = "\n".join(f"- {nom_f}" for nom_f in noms_disponibles[:40])
                        reponse = f"Aucun PDF trouvé, mais voici les fichiers détectés ({len(noms_disponibles)}) :\n\n{liste_txt}"
                    else:
                        reponse = "Aucun document détecté dans les dossiers surveillés pour le moment."
                elif pdfs_disponibles and any(
                    mot in invite.lower()
                    for mot in ["cours", "pdf", "chapitre", "définition", "c'est quoi", "question", "page", "document", "résume"]
                ):
                    mots_q = [
                        m.lower()
                        for m in re.findall(r"[\wÀ-ÿ_-]{3,}", invite)
                        if m.lower()
                        not in {
                            "document", "pdf", "cours", "chapitre", "question", "résume", "resume",
                            "page", "parle", "parler", "quel", "quelle", "quoi", "avec", "dans",
                            "pour", "sur", "les", "des", "une", "est",
                        }
                    ]
                    meilleur_pdf = None
                    meilleur_score = -1
                    for cand in pdfs_disponibles:
                        nom_low = cand.lower()
                        score = sum(1 for mot in mots_q if mot in nom_low)
                        if score > meilleur_score:
                            meilleur_score = score
                            meilleur_pdf = cand
                    premier_pdf = meilleur_pdf if (meilleur_pdf and meilleur_score > 0) else pdfs_disponibles[0]
                    if not (meilleur_pdf and meilleur_score > 0):
                        try:
                            if mots_q:
                                lignes_ch = conn_db.execute("SELECT fichier_nom, page, contenu FROM chunks_pdf").fetchall()
                                classes = []
                                for fn_c, pg_c, ct_c in lignes_ch:
                                    tx_c = ct_c or ""
                                    sc_c = sum(tx_c.lower().count(mk) for mk in mots_q)
                                    if sc_c > 0:
                                        classes.append((sc_c, fn_c, pg_c, tx_c))
                                classes.sort(key=lambda item: item[0], reverse=True)
                                if classes and classes[0][1] in mapping_noms:
                                    premier_pdf = classes[0][1]
                        except Exception:
                            pass
                    if premier_pdf in mapping_noms:
                        ext_rapide, nums_rapides = construire_contexte_rapide_pdf(
                            mapping_noms[premier_pdf], 1, 8, limite_ctx
                        )
                        if ext_rapide:
                            source_brut_ref = ext_rapide[:limite_ctx]
                            pages_ref = nums_rapides
                            contexte_direct = f"Document : {premier_pdf}\nExtrait : {source_brut_ref}"

                docs_session_actifs = st.session_state.get("docs_cloud_texte", {})
                if not contexte_direct and docs_session_actifs:
                    extraits_sess = []
                    total_chars_sess = 0
                    for nom_s, txt_s in docs_session_actifs.items():
                        if not txt_s:
                            continue
                        dispo_s = min(len(txt_s), max(500, limite_ctx - total_chars_sess))
                        if dispo_s <= 0:
                            break
                        extraits_sess.append(f"[Document session : {nom_s}]\n{txt_s[:dispo_s]}")
                        total_chars_sess += dispo_s
                        if total_chars_sess >= limite_ctx:
                            break
                    if extraits_sess:
                        contexte_direct = "Documents importés dans la session en cours :\n\n" + "\n\n".join(extraits_sess)
                        source_brut_ref = contexte_direct

                ignorer_docs = image_pil_active is not None and not re.search(
                    r"(?i)\b(cours|document|pdf|fichier|page|chapitre)\b", invite
                )
                if ignorer_docs:
                    contexte_direct, source_brut_ref, pages_ref = "", "", []
                if not contexte_direct and not ignorer_docs:
                    try:
                        ctx_sem, srcs_sem = rechercher_passages_semantiques(
                            conn_db, invite, obtenir_embedding_local, k=4, max_chars=limite_ctx, seuil=0.6
                        )
                    except Exception:
                        ctx_sem, srcs_sem = "", []
                    if ctx_sem:
                        contexte_direct = "Passages pertinents (cite le fichier et la page) :\n" + ctx_sem
                        source_brut_ref = ctx_sem
                        pages_ref = [pg for _f, pg, _s in srcs_sem]

                if utiliser_cloud:
                    if not autoriser_cloud:
                        reponse = "Envoi vers le Cloud non autorisé. Coche la case correspondante dans le volet latéral."
                    else:
                        base_q = (
                            f"Cite les numéros de page [Page X] quand tu utilises l'extrait.\n{contexte_direct}\n\nQuestion : {invite}"
                            if contexte_direct
                            else invite
                        )
                        prompt_final = f"{base_q}\n\n{_consigne_lecture_claire()}" if EST_CLOUD else base_q
                        hist_ = construire_historique(st.session_state.messages)
                        if hist_:
                            prompt_final = "Historique de la conversation :\n" + hist_ + "\n\n" + prompt_final
                        with st.chat_message("assistant"):
                            reponse = st.write_stream(
                                generer_avec_secours(
                                    "Cloud",
                                    consigne_mode(mode_etude) + prompt_final,
                                    cle_api_saisie,
                                    image_pil=image_pil_active,
                                    persona=PERSONA_HERMES,
                                    modele_local=MODELE_LOCAL,
                                    modele_cloud=MODELE_CLOUD,
                                )
                            )
                        if contexte_direct:
                            reponse = verifier_et_formater_reponse_pdf(reponse, source_brut_ref, pages_ref)
                        if EST_CLOUD and isinstance(reponse, str):
                            reponse = _nettoyer_pour_lecture_humaine(reponse)
                else:
                    prompt_final = (
                        f"Réponds brièvement et clairement en français en citant [Page X] si applicable.\n{contexte_direct}\n\nQuestion : {invite}"
                        if contexte_direct
                        else f"Réponds brièvement et clairement en français.\nQuestion : {invite}"
                    )
                    hist_ = construire_historique(st.session_state.messages)
                    if hist_:
                        prompt_final = "Historique de la conversation :\n" + hist_ + "\n\n" + prompt_final
                    with st.chat_message("assistant"):
                        reponse = st.write_stream(
                            generer_avec_secours(
                                "Local",
                                consigne_mode(mode_etude) + prompt_final,
                                image_pil=image_pil_active,
                                persona=PERSONA_HERMES,
                                modele_local=MODELE_LOCAL,
                            )
                        )
                    if contexte_direct:
                        reponse = verifier_et_formater_reponse_pdf(reponse, source_brut_ref, pages_ref)
        except Exception as exc:
            reponse = f"Erreur lors de la réponse : {exc}"

        st.session_state.messages.append({"role": "assistant", "content": reponse})
        st.session_state.conv_id = sauvegarder_conversation(
            conn_db, st.session_state.conv_id, st.session_state.messages
        )
        st.rerun()

with onglet_docs:
    import io

    st.subheader("Importer des documents (session en ligne)")
    st.caption(
        "Les fichiers importés restent uniquement dans ta session actuelle et ne sont pas enregistrés sur le serveur."
    )

    docs_cloud = st.file_uploader(
        "Choisis un ou plusieurs fichiers (TXT, MD, PDF, DOCX)",
        type=["txt", "md", "pdf", "docx"],
        accept_multiple_files=True,
        key="docs_cloud_upload",
    )

    st.session_state.setdefault("docs_cloud_texte", {})

    if docs_cloud:
        for f in docs_cloud:
            ext = f.name.rsplit(".", 1)[-1].lower()
            texte = ""
            if ext in ("txt", "md"):
                texte = f.getvalue().decode("utf-8", errors="ignore")
            elif ext == "pdf":
                try:
                    from pypdf import PdfReader

                    lecteur = PdfReader(io.BytesIO(f.getvalue()))
                    texte = "\n".join((p.extract_text() or "") for p in lecteur.pages)
                except Exception as e:
                    texte = f"[Erreur lecture PDF : {e}]"
            elif ext == "docx":
                try:
                    from docx import Document

                    doc = Document(io.BytesIO(f.getvalue()))
                    texte = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
                except Exception as e:
                    texte = f"[Erreur lecture DOCX : {e}]"
            st.session_state["docs_cloud_texte"][f.name] = texte

    if st.session_state["docs_cloud_texte"]:
        st.success(f"{len(st.session_state['docs_cloud_texte'])} document(s) chargé(s) en mémoire.")
        for nom_doc, contenu_doc in st.session_state["docs_cloud_texte"].items():
            with st.expander(f"📄 {nom_doc} ({len(contenu_doc)} caractères)"):
                st.text(contenu_doc[:2000] + ("..." if len(contenu_doc) > 2000 else ""))


with onglet_docs:
    sel_nom = st.selectbox("Fichiers trouvés (par nom)", noms_filtres if noms_filtres else ["Aucun résultat"])
    col_btn, _ = st.columns([1, 4])
    with col_btn:
        if st.button("Ouvrir", type="primary", use_container_width=True):
            if sel_nom in mapping_noms:
                try:
                    ouvrir_fichier_systeme(mapping_noms[sel_nom])
                    st.success(f"Ouverture de {sel_nom}")
                except Exception as exc:
                    st.error(str(exc))

    st.divider()
    _docs_sess_noms = list(st.session_state.get("docs_cloud_texte", {}).keys())
    _options_docs_sb = _docs_sess_noms + [p for p in pdfs_disponibles if p not in _docs_sess_noms]
    pdf_cible = st.selectbox(
        "Document",
        _options_docs_sb if _options_docs_sb else ["Aucun document détecté"],
    )

    with st.expander("Paramètres de lecture et d'indexation", expanded=False):
        c_p1, c_p2, c_p3 = st.columns(3)
        p_debut = c_p1.number_input("Page début", min_value=1, value=1)
        p_fin = c_p2.number_input("Page fin", min_value=1, value=17)
        max_car = c_p3.number_input("Limite caractères", min_value=2000, value=24000, step=2000)

    c_act1, c_act2 = st.columns(2)
    with c_act1:
        if st.button("Résumer ce document", use_container_width=True):
            docs_sess = st.session_state.get("docs_cloud_texte", {})
            if pdf_cible in docs_sess:
                try:
                    texte_brut = docs_sess[pdf_cible][: int(max_car)]
                    prompt_res = (
                        f"Résume de façon claire et structurée ce document ({pdf_cible}). "
                        f"{_consigne_lecture_claire() if EST_CLOUD else ''}\n\n{texte_brut}"
                    )
                    with st.spinner("Résumé en cours..."):
                        res = (
                            generer_texte_cloud(prompt_res, cle_api_saisie, MODELE_CLOUD)
                            if (utiliser_cloud and autoriser_cloud)
                            else generer_texte_local(prompt_res, MODELE_LOCAL)
                        )
                    if EST_CLOUD and isinstance(res, str):
                        res = _nettoyer_pour_lecture_humaine(res)
                    st.session_state.resumes_session[pdf_cible] = {
                        "resume": res,
                        "extrait": texte_brut[:12000],
                        "pages": [],
                    }
                    st.markdown(res)
                except Exception as exc:
                    st.error(f"Erreur résumé : {exc}")
            elif pdf_cible in mapping_noms:
                try:
                    pages = extraire_texte_pdf_pages(
                        mapping_noms[pdf_cible], int(p_debut), int(p_fin), int(max_car)
                    )
                    texte_brut = "\n\n".join(f"[Page {pg}] {tx}" for pg, tx in pages)
                    nums_pages = [pg for pg, _ in pages]
                    prompt_res = (
                        f"Résume de façon claire et structurée ce document ({pdf_cible}) "
                        f"en mentionnant les pages [Page X]. "
                        f"{_consigne_lecture_claire() if EST_CLOUD else ''}\n\n{texte_brut}"
                    )
                    with st.spinner("Résumé en cours..."):
                        res = (
                            generer_texte_cloud(prompt_res, cle_api_saisie, MODELE_CLOUD)
                            if (utiliser_cloud and autoriser_cloud)
                            else generer_texte_local(prompt_res, MODELE_LOCAL)
                        )
                    res_verifie = verifier_et_formater_reponse_pdf(res, texte_brut, nums_pages)
                    st.session_state.resumes_session[pdf_cible] = {
                        "resume": res_verifie,
                        "extrait": texte_brut[:12000],
                        "pages": nums_pages,
                    }
                    st.markdown(res_verifie)
                except Exception as exc:
                    st.error(f"Erreur résumé : {exc}")

    with c_act2:
        if st.button("Indexer ce PDF (optionnel)", type="secondary", use_container_width=True):
            if pdf_cible in mapping_noms:
                try:
                    with st.spinner("Indexation locale via Ollama..."):
                        nb = indexer_pdf_sqlite(
                            conn_db,
                            mapping_noms[pdf_cible],
                            int(p_debut),
                            min(int(p_fin), int(p_debut) + 14),
                            obtenir_embedding_local,
                        )
                    st.success(f"{nb} extrait(s) indexé(s) pour {pdf_cible}.")
                except Exception as exc:
                    st.error(f"Erreur indexation : {exc}")

    question_doc = st.text_input("Question sur ce document", placeholder="Ex : c'est quoi l'injection ?")
    if st.button("Poser la question", type="primary"):
        if question_doc.strip():
            try:
                info_cible = st.session_state.get("resumes_session", {}).get(pdf_cible)
                limite_q = 10000 if (utiliser_cloud and autoriser_cloud) else 3200
                if info_cible:
                    ext_cible = info_cible.get("extrait", "")[:limite_q]
                    res_cible = info_cible.get("resume", "")[:1000]
                    pages_cible = info_cible.get("pages", [])
                    prompt_q = (
                        f"Document : {pdf_cible}\n"
                        f"Résumé : {res_cible}\n"
                        f"Extrait : {ext_cible}\n\n"
                        f"Question : {question_doc.strip()}\n"
                        "Cite les numéros de page [Page X]."
                    )
                elif pdf_cible in st.session_state.get("docs_cloud_texte", {}):
                    ext_cible = st.session_state["docs_cloud_texte"][pdf_cible][:limite_q]
                    pages_cible = []
                    prompt_q = (
                        f"Document : {pdf_cible}\nExtrait : {ext_cible}\n\n"
                        f"Question : {question_doc.strip()}"
                    )
                    if EST_CLOUD:
                        prompt_q += "\n" + _consigne_lecture_claire()
                elif pdf_cible in mapping_noms:
                    ext_cible, pages_cible = construire_contexte_rapide_pdf(
                        mapping_noms[pdf_cible], int(p_debut), int(p_fin), limite_q
                    )
                    ext_cible = ext_cible[:limite_q]
                    prompt_q = (
                        f"Document : {pdf_cible}\nExtrait : {ext_cible}\n\n"
                        f"Question : {question_doc.strip()}\nCite les numéros de page [Page X]."
                    )
                else:
                    ext_cible, pages_cible = "", []
                    prompt_q = question_doc.strip()

                with st.spinner("Réponse rapide..."):
                    rep_q = (
                        generer_texte_cloud(prompt_q, cle_api_saisie, MODELE_CLOUD)
                        if (utiliser_cloud and autoriser_cloud)
                        else generer_texte_local(f"Réponds brièvement en français.\n{prompt_q}", MODELE_LOCAL)
                    )
                rep_finale = verifier_et_formater_reponse_pdf(rep_q, ext_cible, pages_cible)
                if EST_CLOUD and isinstance(rep_finale, str):
                    rep_finale = _nettoyer_pour_lecture_humaine(rep_finale)
                st.markdown(rep_finale)
            except Exception as exc:
                st.error(f"Erreur lors de la réponse : {exc}")

with onglet_orga:
    st.subheader("Déplacer ou renommer un fichier")
    cible_orga = st.selectbox(
        "Fichier cible", noms_filtres if noms_filtres else ["Aucun fichier"], key="cible_orga"
    )
    nouveau_nom = st.text_input("Nouveau nom (optionnel)", placeholder="Laisser vide pour garder le nom actuel")
    destinations = {d.name: d for d in dossiers_surveilles()}
    dest_nom = st.selectbox("Dossier de destination", list(destinations.keys()) if destinations else ["Documents"])

    if st.button("Appliquer le déplacement / renommage", type="primary"):
        if not autoriser_actions:
            st.warning("Active d'abord l'autorisation des actions sur les fichiers.")
        elif cible_orga in mapping_noms and dest_nom in destinations:
            src = Path(mapping_noms[cible_orga])
            final_name = nouveau_nom.strip() if nouveau_nom.strip() else src.name
            if not Path(final_name).suffix and src.suffix:
                final_name = Path(final_name).name
                if final_name and src.suffix and not final_name.lower().endswith(src.suffix.lower()):
                    final_name += src.suffix
            base_dest = Path(destinations[dest_nom]).resolve()
            dst = (base_dest / final_name).resolve()
            if not final_name or not dst.is_relative_to(base_dest) or dst == base_dest:
                st.error("Nom ou chemin de destination invalide.")
                st.stop()
            if dst.exists():
                st.warning("Un fichier du même nom existe déjà.")
                st.stop()
            try:
                os.replace(str(src), str(dst))
                conn_db.execute(
                    "INSERT INTO journal_actions (action, source_path, dest_path, meta_json) VALUES (?, ?, ?, ?)",
                    ("deplacer", str(src), str(dst), json.dumps({"nom": final_name})),
                )
                conn_db.commit()
                st.session_state.scan_token += 1
                charger_index_fichiers.clear()
                st.success(f"Fichier enregistré sous : {final_name}")
            except Exception as exc:
                st.error(f"Erreur : {exc}")

    st.divider()
    st.subheader("Photos détectées (par nom)")
    filtre_photo = st.text_input(
        "Filtrer les photos", placeholder="Ex : capture, photo, schema..."
    )
    liste_ph = (
        [p for p in photos_disponibles if filtre_photo.strip().lower() in p.lower()]
        if filtre_photo.strip()
        else photos_disponibles
    )
    masquer_icones = st.checkbox(
        "Masquer icônes et ressources système", value=True, key="masquer_icones_photos"
    )
    mots_bruit = (
        "_idle_", "_icon0", "default_avatar", "fifasetup", "background",
        "sidebar", "ic_launcher", "icone_hermes", "hashlib-blake2-tree",
    )
    base_ph = [
        ph for ph in liste_ph if not (masquer_icones and any(b in ph.lower() for b in mots_bruit))
    ]
    if base_ph:
        st.markdown("\n".join(f"{i}. `{ph}`" for i, ph in enumerate(base_ph[:25], start=1)))
    else:
        st.write("Aucune photo correspondante.")

with onglet_diag:
    st.subheader("État du système")
    nb_chunks_total = conn_db.execute("SELECT COUNT(*) FROM chunks_pdf").fetchone()[0]
    nb_convs = conn_db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    st.write(f"Version : v{APP_VERSION}")
    st.write(f"Modèle local : {MODELE_LOCAL}")
    st.write(f"Modèle embeddings : {MODELE_EMBED}")
    st.write(f"Modèle cloud : {MODELE_CLOUD}")
    st.write(f"Fichiers détectés : {len(fichiers_trouves)}")
    st.write(f"Documents PDF : {len(pdfs_disponibles)}")
    st.write(f"Photos : {len(photos_disponibles)}")
    st.write(f"Conversations enregistrées : {nb_convs}")
    st.write(f"Extraits indexés dans SQLite : {nb_chunks_total}")
