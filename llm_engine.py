# -*- coding: utf-8 -*-
"""llm_engine.py : appels modèles locaux (Ollama) et cloud (Gemini)."""
from __future__ import annotations

import base64
import io
import os
import re

import numpy as np
import requests

from hermes_extras import (
    generer_cloud_stream,
    generer_local_stream,
    generer_avec_secours,
    rechercher_passages_semantiques,
)

MODELE_LOCAL = "llama3.2:latest"
MODELE_EMBED = "nomic-embed-text"
OLLAMA_BASE = "http://localhost:11434"
OLLAMA_EMBED_URL = f"{OLLAMA_BASE}/api/embeddings"
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE}/api/generate"
MODELE_CLOUD = "gemini-flash-lite-latest"
PERSONA_HERMES = "Tu es Herm?s IA, un assistant personnel modulaire pour PC d?velopp? en Python avec Streamlit, SQLite, Ollama (mod?le local) et Gemini (mode Cloud optionnel). Tes vraies capacit?s : rechercher, ouvrir, renommer ou d?placer des fichiers dans les dossiers autoris?s, lire et r?sumer des PDF/documents, indexer et interroger des extraits via recherche s?mantique, analyser une image jointe et m?moriser des pr?f?rences/conversations. Tu n'as ni microphone en direct ni capteur GPS : n'invente jamais de reconnaissance vocale ou de localisation. R?ponds toujours en fran?ais, de fa?on claire, honn?te et concise."


def obtenir_embedding_local(texte: str) -> np.ndarray:
    embed_url = f"{OLLAMA_BASE}/api/embed"
    r = requests.post(embed_url, json={"model": MODELE_EMBED, "input": texte}, timeout=120)
    if r.status_code == 404:
        r = requests.post(OLLAMA_EMBED_URL, json={"model": MODELE_EMBED, "prompt": texte}, timeout=120)
    r.raise_for_status()
    data = r.json()
    emb = None
    if isinstance(data.get("embeddings"), list) and data["embeddings"]:
        emb = data["embeddings"][0]
    elif isinstance(data.get("embedding"), list):
        emb = data.get("embedding")
    if not isinstance(emb, list) or not emb:
        raise ValueError("Embedding vide renvoyé par Ollama (vérifiez : ollama pull nomic-embed-text).")
    return np.asarray(emb, dtype=np.float32)


def similarite_cosinus_np(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def generer_texte_local(prompt: str, modele: str = MODELE_LOCAL) -> str:
    instruction_locale = PERSONA_HERMES + "\n\n"
    plein = instruction_locale + prompt
    prompt_court = plein if len(plein) <= 9000 else (plein[:4000] + "\n...\n" + plein[-4900:])
    r = requests.post(
        OLLAMA_GENERATE_URL,
        json={
            "model": modele,
            "prompt": prompt_court,
            "stream": False,
            "keep_alive": "15m",
            "options": {
                "num_ctx": 4096,
                "num_predict": 500,
                "temperature": 0.2,
            },
        },
        timeout=120,
    )
    r.raise_for_status()
    return str(r.json().get("response", "")).strip()


def liberer_memoire_ollama(modele: str = MODELE_LOCAL) -> str:
    r = requests.post(
        OLLAMA_GENERATE_URL,
        json={"model": modele, "prompt": "", "stream": False, "keep_alive": 0},
        timeout=15,
    )
    r.raise_for_status()
    return f"Mémoire libérée pour {modele}."


def nettoyer_erreur_api(msg: str) -> str:
    return re.sub(r"([?&]key=)[^&\s]+", r"\1[MASQUEE]", str(msg))


def generer_texte_cloud(prompt: str, api_key: str, modele: str = MODELE_CLOUD, image_pil=None) -> str:
    cle = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
    if not cle:
        raise RuntimeError("Renseigne ta clé API Gemini dans le volet latéral pour utiliser le mode Cloud.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent?key={cle}"
    prefixe_cloud = PERSONA_HERMES + " (mode Cloud via Gemini.)\n\n"
    prompt_cloud = prefixe_cloud + str(prompt)
    parties_cloud = [{"text": prompt_cloud}]
    if image_pil is not None:
        buf_img = io.BytesIO()
        img_rgb = image_pil.convert("RGB")
        img_rgb.save(buf_img, format="JPEG", quality=88)
        b64_img = base64.b64encode(buf_img.getvalue()).decode("ascii")
        parties_cloud.append(
            {
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": b64_img,
                }
            }
        )
    payload = {"contents": [{"parts": parties_cloud}]}
    r = requests.post(url, json=payload, timeout=120)
    r.raise_for_status()
    data = r.json()
    candidats = data.get("candidates", [])
    if candidats:
        parts = candidats[0].get("content", {}).get("parts", [])
        if parts and "text" in parts[0]:
            return str(parts[0]["text"]).strip()
    return ""


__all__ = [
    "MODELE_LOCAL",
    "MODELE_EMBED",
    "OLLAMA_BASE",
    "OLLAMA_EMBED_URL",
    "OLLAMA_GENERATE_URL",
    "MODELE_CLOUD",
    "PERSONA_HERMES",
    "obtenir_embedding_local",
    "similarite_cosinus_np",
    "generer_texte_local",
    "liberer_memoire_ollama",
    "nettoyer_erreur_api",
    "generer_texte_cloud",
    "generer_cloud_stream",
    "generer_local_stream",
    "generer_avec_secours",
    "rechercher_passages_semantiques",
]

def generer_avec_secours(
    mode: str,
    prompt: str,
    api_key: str = "",
    image_pil=None,
    persona: str = PERSONA_HERMES,
    modele_local: str = MODELE_LOCAL,
    modele_cloud: str = MODELE_CLOUD,
):
    from hermes_extras import generer_avec_secours as _gen_secours
    return _gen_secours(
        mode=mode,
        prompt=prompt,
        api_key=api_key,
        image_pil=image_pil,
        persona=persona,
        modele_local=modele_local,
        modele_cloud=modele_cloud,
    )


def rechercher_passages_semantiques(
    conn,
    question: str,
    embed_fn,
    k: int = 4,
    max_chars: int = 3200,
    seuil: float = 0.45,
):
    from hermes_extras import rechercher_passages_semantiques as _rech_sem
    return _rech_sem(
        conn=conn,
        question=question,
        embed_fn=embed_fn,
        k=k,
        max_chars=max_chars,
        seuil=seuil,
    )
