# -*- coding: utf-8 -*-
"""
hermes_extras.py : extensions pour Hermès IA (à placer à côté de app.py).

Contenu :
  - réponses en continu (streaming) en local (Ollama) et en cloud (Gemini)
  - bascule automatique cloud -> local en cas d'erreur (clé, quota, modèle...)
  - analyse d'image en local (modèle vision Ollama) ou en cloud
  - lecture de Word, Excel, PowerPoint (+ PDF, txt, csv...)
  - recherche sémantique dans les PDF indexés (citations fichier / page)
  - modes de réponse : réflexion, résumé, quiz, fiche de révision
  - export de la conversation en Markdown

La clé Gemini est envoyée dans l'en-tête HTTP (jamais dans l'URL),
donc elle n'apparaît pas dans les messages d'erreur.
"""
from __future__ import annotations

import base64
import io
import json
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import requests

OLLAMA_BASE = "http://localhost:11434"
MODELE_LOCAL_DEFAUT = "llama3.2:latest"
MODELE_CLOUD_DEFAUT = "gemini-flash-lite-latest"

# Modèle vision local. Installe-le une fois avec :  ollama pull llava
# (alternatives : "llama3.2-vision", "gemma3:4b", "moondream" pour un PC léger)
MODELE_VISION = "llava"

PERSONA_DEFAUT = "Tu es Hermes, un assistant IA utile, clair, concis et bienveillant. Tu réponds en français."


# ----------------------------------------------------------------------------
# Modes de réponse
# ----------------------------------------------------------------------------
MODES_ETUDE = {
    "Normal": "",
    "Réflexion (étape par étape)": (
        "Raisonne étape par étape de façon claire et ordonnée, puis donne la réponse finale."
    ),
    "Résumé": "Résume le contenu concerné en 8 points clairs maximum.",
    "Quiz": (
        "Crée 5 questions à choix multiples (4 options chacune) sur le contenu concerné, "
        "puis donne les réponses corrigées à la fin."
    ),
    "Fiche de révision": (
        "Crée une fiche de révision : définitions, formules ou idées clés, pièges à éviter."
    ),
}


def consigne_mode(mode: str) -> str:
    """Texte à placer devant le prompt selon le mode choisi (vide si Normal)."""
    c = MODES_ETUDE.get(mode or "", "")
    return (c + "\n\n") if c else ""


# ----------------------------------------------------------------------------
# Lecture de fichiers (Word, Excel, PowerPoint, PDF, texte)
# ----------------------------------------------------------------------------
def extraire_texte_bureautique(chemin_str: str, max_chars: int = 9000) -> str:
    chemin = Path(chemin_str)
    if not chemin.exists() or not chemin.is_file():
        return ""
    ext = chemin.suffix.lower()
    try:
        if ext == ".docx":
            texte = _lire_docx(chemin)
        elif ext in {".xlsx", ".xlsm"}:
            texte = _lire_xlsx(chemin)
        elif ext == ".pptx":
            texte = _lire_pptx(chemin)
        elif ext == ".pdf":
            texte = _lire_pdf(chemin, max_chars)
        elif ext in {".doc", ".xls", ".ppt"}:
            return (
                f"[Ancien format {ext} non lisible directement : "
                f"enregistre le fichier en {ext}x puis réessaie.]"
            )
        else:
            texte = chemin.read_text(encoding="utf-8", errors="replace")
    except ImportError as exc:
        paquet = {"docx": "python-docx", "openpyxl": "openpyxl", "pptx": "python-pptx", "pypdf": "pypdf"}.get(
            getattr(exc, "name", "") or "", "la bibliothèque requise"
        )
        return f"[Installe {paquet} pour lire ce fichier : pip install {paquet}]"
    except Exception as exc:  # fichier corrompu, protégé, etc.
        return f"[Erreur de lecture de {chemin.name} : {exc}]"
    return texte[:max_chars]


def _lire_docx(chemin: Path) -> str:
    from docx import Document

    doc = Document(str(chemin))
    morceaux = [p.text for p in doc.paragraphs if p.text.strip()]
    for tableau in doc.tables:
        for ligne in tableau.rows:
            cellules = [c.text.strip() for c in ligne.cells]
            if any(cellules):
                morceaux.append(" | ".join(cellules))
    return "\n".join(morceaux)


def _lire_xlsx(chemin: Path, max_lignes: int = 200) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(chemin), read_only=True, data_only=True)
    morceaux = []
    try:
        for feuille in wb.worksheets:
            morceaux.append(f"[Feuille : {feuille.title}]")
            for i, ligne in enumerate(feuille.iter_rows(values_only=True)):
                if i >= max_lignes:
                    morceaux.append("...")
                    break
                cellules = ["" if v is None else str(v) for v in ligne]
                if any(c.strip() for c in cellules):
                    morceaux.append(" | ".join(cellules))
    finally:
        wb.close()
    return "\n".join(morceaux)


def _lire_pptx(chemin: Path) -> str:
    from pptx import Presentation

    prs = Presentation(str(chemin))
    morceaux = []
    for num, diapo in enumerate(prs.slides, start=1):
        textes = []
        for forme in diapo.shapes:
            if getattr(forme, "has_text_frame", False) and forme.text_frame.text.strip():
                textes.append(forme.text_frame.text.strip())
        if textes:
            morceaux.append(f"[Diapo {num}] " + " / ".join(textes))
    return "\n".join(morceaux)


def _lire_pdf(chemin: Path, max_chars: int) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(chemin))
    morceaux, total = [], 0
    for num, page in enumerate(reader.pages[:25], start=1):
        t = (page.extract_text() or "").strip()
        if t:
            morceaux.append(f"[Page {num}] {t}")
            total += len(t)
        if total >= max_chars:
            break
    return "\n".join(morceaux)


# ----------------------------------------------------------------------------
# Recherche sémantique dans les PDF indexés (table chunks_pdf)
# ----------------------------------------------------------------------------
def rechercher_passages_semantiques(
    conn,
    question: str,
    embed_fn,
    k: int = 4,
    max_chars: int = 3200,
    seuil: float = 0.45,
):
    """
    Retourne (contexte_texte, sources) où sources = [(fichier, page, score), ...].
    Contexte vide si rien d'assez pertinent. Le seuil (0 à 1) est à ajuster :
    plus il est haut, plus Hermes est strict.
    """
    lignes = conn.execute(
        "SELECT fichier_nom, page, contenu, embedding_json FROM chunks_pdf"
    ).fetchall()
    if not lignes or not (question or "").strip():
        return "", []

    q = np.asarray(embed_fn(question), dtype=np.float32)
    nq = float(np.linalg.norm(q))
    if nq == 0.0:
        return "", []

    candidats = []
    for fichier, page, contenu, emb_json in lignes:
        try:
            v = np.asarray(json.loads(emb_json), dtype=np.float32)
        except Exception:
            continue
        if v.shape != q.shape:
            continue
        nv = float(np.linalg.norm(v))
        if nv == 0.0:
            continue
        score = float(np.dot(q, v) / (nq * nv))
        if score >= seuil:
            candidats.append((score, fichier, int(page), contenu))

    candidats.sort(key=lambda t: t[0], reverse=True)
    parties, sources, total = [], [], 0
    for score, fichier, page, contenu in candidats[:k]:
        bloc = f"[Fichier : {fichier} | Page {page}] {contenu.strip()}"
        if total + len(bloc) > max_chars and parties:
            break
        parties.append(bloc[: max(200, max_chars - total)])
        sources.append((fichier, page, round(score, 2)))
        total += len(bloc)
    return "\n\n".join(parties), sources


# ----------------------------------------------------------------------------
# Génération en continu
# ----------------------------------------------------------------------------
def _image_vers_b64(image_pil) -> str:
    buf = io.BytesIO()
    image_pil.convert("RGB").save(buf, format="JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def generer_local_stream(
    prompt: str,
    modele: str = MODELE_LOCAL_DEFAUT,
    persona: str = PERSONA_DEFAUT,
    image_pil=None,
    ollama_base: str = OLLAMA_BASE,
):
    """Générateur : produit le texte morceau par morceau depuis Ollama."""
    plein = persona + "\n\n" + prompt
    court = plein if len(plein) <= 9000 else (plein[:4000] + "\n...\n" + plein[-4900:])
    corps = {
        "model": modele,
        "prompt": court,
        "stream": True,
        "keep_alive": "15m",
        "options": {"num_ctx": 4096, "num_predict": 600, "temperature": 0.2},
    }
    if image_pil is not None:
        corps["model"] = MODELE_VISION
        corps["images"] = [_image_vers_b64(image_pil)]

    with requests.post(f"{ollama_base}/api/generate", json=corps, stream=True, timeout=120) as r:
        if r.status_code == 404 and image_pil is not None:
            raise RuntimeError(f"Modèle vision absent. Lance : ollama pull {MODELE_VISION}")
        r.raise_for_status()
        for ligne in r.iter_lines():
            if not ligne:
                continue
            data = json.loads(ligne)
            if data.get("error"):
                raise RuntimeError(str(data["error"]))
            morceau = data.get("response", "")
            if morceau:
                yield morceau
            if data.get("done"):
                break


def generer_cloud_stream(
    prompt: str,
    api_key: str,
    modele: str = MODELE_CLOUD_DEFAUT,
    persona: str = PERSONA_DEFAUT,
    image_pil=None,
):
    """Générateur : produit le texte morceau par morceau depuis Gemini (SSE)."""
    cle = (api_key or "").strip()
    if not cle:
        raise RuntimeError("clé API Gemini manquante")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{modele}:streamGenerateContent?alt=sse"
    )
    parties = [{"text": persona + " (mode Cloud via Gemini.)\n\n" + str(prompt)}]
    if image_pil is not None:
        parties.append({"inline_data": {"mime_type": "image/jpeg", "data": _image_vers_b64(image_pil)}})

    with requests.post(
        url,
        json={"contents": [{"parts": parties}]},
        headers={"x-goog-api-key": cle},
        stream=True,
        timeout=120,
    ) as r:
        r.raise_for_status()
        r.encoding = "utf-8"
        for ligne in r.iter_lines(decode_unicode=True):
            if not ligne or not ligne.startswith("data:"):
                continue
            try:
                data = json.loads(ligne[5:].strip())
            except Exception:
                continue
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    if "text" in part:
                        yield part["text"]


def _message_erreur(exc: Exception) -> str:
    """Message court et lisible, sans jamais exposer la clé API."""
    rep = getattr(exc, "response", None)
    code = getattr(rep, "status_code", None)
    if code in (400, 401, 403):
        return "clé API invalide ou non autorisée"
    if code == 404:
        return "modèle introuvable"
    if code == 429:
        return "quota dépassé"
    if code and code >= 500:
        return "service Gemini momentanément indisponible"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "pas de connexion"
    if isinstance(exc, requests.exceptions.Timeout):
        return "délai dépassé"
    texte = re.sub(r"([?&]key=)[^&\s]+", r"\1[MASQUEE]", str(exc))
    return texte[:120]


def generer_avec_secours(
    mode: str,
    prompt: str,
    api_key: str = "",
    image_pil=None,
    persona: str = PERSONA_DEFAUT,
    modele_local: str = MODELE_LOCAL_DEFAUT,
    modele_cloud: str = MODELE_CLOUD_DEFAUT,
):
    """
    Générateur de texte pour st.write_stream.
    mode = "Cloud" : essaie Gemini, puis bascule automatiquement sur Ollama en cas d'erreur.
    mode = "Local" : Ollama uniquement.
    """
    if mode == "Cloud":
        emis = False
        try:
            for morceau in generer_cloud_stream(prompt, api_key, modele_cloud, persona, image_pil):
                emis = True
                yield morceau
            if emis:
                return
            raise RuntimeError("réponse vide du cloud")
        except Exception as exc:
            if emis:
                yield "\n\n⚠️ Connexion cloud interrompue : la réponse est peut-être incomplète."
                return
            yield f"⚠️ Cloud indisponible ({_message_erreur(exc)}). Bascule en local.\n\n"

    try:
        yield from generer_local_stream(prompt, modele_local, persona, image_pil)
    except requests.exceptions.ConnectionError:
        yield "Erreur : Ollama ne répond pas. Lance Ollama puis réessaie."
    except Exception as exc:
        yield f"Erreur locale : {_message_erreur(exc)}"


# ----------------------------------------------------------------------------
# Export
# ----------------------------------------------------------------------------
def exporter_conversation_markdown(messages: list[dict]) -> str:
    lignes = [
        "# Conversation Hermes IA",
        f"*Exportée le {datetime.now().strftime('%d/%m/%Y à %H:%M')}*",
        "",
    ]
    for m in messages:
        auteur = "Toi" if m.get("role") == "user" else "Hermes"
        lignes.append(f"**{auteur} :**")
        lignes.append("")
        lignes.append(str(m.get("content", "")))
        lignes.append("")
    return "\n".join(lignes)