# -*- coding: utf-8 -*-
"""rag_store.py : base SQLite, conversations, scan fichiers, lecture PDF et recherche."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3

DB_PATH = Path(r"C:\AgentIA\hermes_rag.sqlite")


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chunks_pdf (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fichier_nom TEXT NOT NULL,
            page INTEGER NOT NULL,
            contenu TEXT NOT NULL,
            embedding_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS journal_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            source_path TEXT,
            dest_path TEXT,
            meta_json TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titre TEXT NOT NULL,
            messages_json TEXT NOT NULL,
            date_maj TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def sauvegarder_conversation(conn: sqlite3.Connection, conv_id: int | None, messages: list[dict]) -> int:
    user_msgs = [
        m["content"].strip()
        for m in messages
        if m.get("role") == "user" and str(m.get("content", "")).strip()
    ]
    if not user_msgs:
        return conv_id or 0
    titre = user_msgs[0][:48] + ("..." if len(user_msgs[0]) > 48 else "")
    maintenant = datetime.now().isoformat(timespec="seconds")
    payload = json.dumps(messages, ensure_ascii=False)

    if conv_id:
        conn.execute(
            "UPDATE conversations SET titre = ?, messages_json = ?, date_maj = ? WHERE id = ?",
            (titre, payload, maintenant, conv_id),
        )
        conn.commit()
        return conv_id
    cur = conn.execute(
        "INSERT INTO conversations (titre, messages_json, date_maj) VALUES (?, ?, ?)",
        (titre, payload, maintenant),
    )
    conn.commit()
    return int(cur.lastrowid)


def lister_conversations(conn: sqlite3.Connection, limite: int = 15) -> list[tuple[int, str, str]]:
    return conn.execute(
        "SELECT id, titre, date_maj FROM conversations ORDER BY id DESC LIMIT ?",
        (limite,),
    ).fetchall()


def supprimer_conversation(conn: sqlite3.Connection, conv_id: int) -> None:
    if not conv_id:
        return
    conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
    conn.commit()


def effacer_toutes_conversations(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM conversations")
    conn.commit()


def charger_conversation_par_id(conn: sqlite3.Connection, conv_id: int) -> list[dict] | None:
    row = conn.execute("SELECT messages_json FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if not row:
        return None
    try:
        data = json.loads(row[0])
        return data if isinstance(data, list) and data else None
    except Exception:
        return None


def dossiers_surveilles() -> list[Path]:
    dossiers = []
    for nom in ["Documents", "Desktop", "Pictures", "Downloads"]:
        p_od = Path.home() / "OneDrive" / nom
        p_std = Path.home() / nom
        if p_od.exists():
            dossiers.append(p_od)
        elif p_std.exists():
            dossiers.append(p_std)
    return dossiers


def scanner_fichiers_rapide(max_items: int = 12000) -> list[str]:
    resultats = []
    for base in dossiers_surveilles():
        try:
            for root, _, files in os.walk(base):
                for fname in files:
                    resultats.append(os.path.join(root, fname))
                    if len(resultats) >= max_items:
                        return resultats
        except OSError:
            continue
    return resultats


def ouvrir_fichier_systeme(chemin: str) -> None:
    p = Path(chemin)
    if not p.exists():
        raise FileNotFoundError(f"Fichier introuvable : {p.name}")
    os.startfile(str(p))


def extraire_texte_pdf_pages(
    chemin_pdf: str, page_debut: int = 1, page_fin: int = 15, max_chars: int = 24000
) -> list[tuple[int, str]]:
    try:
        from pypdf import PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader
        except ImportError as exc:
            raise RuntimeError("Installez pypdf (pip install pypdf) pour lire les PDF.") from exc

    reader = PdfReader(chemin_pdf)
    total = len(reader.pages)
    debut = max(1, min(page_debut, total)) if total > 0 else 1
    fin = max(debut, min(page_fin, total)) if total > 0 else 1

    pages_extraites = []
    cumul = 0
    for num_page in range(debut, fin + 1):
        txt_page = (reader.pages[num_page - 1].extract_text() or "").strip()
        if txt_page:
            reste = max_chars - cumul
            if reste <= 0:
                break
            extrait = txt_page[:reste]
            pages_extraites.append((num_page, extrait))
            cumul += len(extrait)
    return pages_extraites


def construire_contexte_rapide_pdf(
    chemin_pdf: str, page_debut: int, page_fin: int, max_chars: int
) -> tuple[str, list[int]]:
    try:
        pages = extraire_texte_pdf_pages(chemin_pdf, int(page_debut), int(page_fin), int(max_chars))
        if not pages:
            return "", []
        nums = [pg for pg, _ in pages]
        return "\n\n".join(f"[Page {pg}] {tx}" for pg, tx in pages), nums
    except Exception:
        return "", []


def indexer_pdf_sqlite(
    conn: sqlite3.Connection, chemin_pdf: str, page_debut: int, page_fin: int, embed_fn
) -> int:
    nom_pdf = Path(chemin_pdf).name
    pages = extraire_texte_pdf_pages(chemin_pdf, page_debut, page_fin, max_chars=80000)
    conn.execute("DELETE FROM chunks_pdf WHERE fichier_nom = ?", (nom_pdf,))
    ajoutes = 0
    for num_page, texte in pages:
        morceaux = [texte[i : i + 900] for i in range(0, len(texte), 750)]
        for morceau in morceaux:
            morceau_clean = morceau.strip()
            if len(morceau_clean) < 25:
                continue
            emb = embed_fn(morceau_clean)
            emb_liste = emb.tolist() if hasattr(emb, "tolist") else list(emb)
            conn.execute(
                "INSERT INTO chunks_pdf (fichier_nom, page, contenu, embedding_json) VALUES (?, ?, ?, ?)",
                (nom_pdf, num_page, morceau_clean, json.dumps(emb_liste)),
            )
            ajoutes += 1
    conn.commit()
    return ajoutes


def rechercher_documents_multi(
    conn_db: sqlite3.Connection, requete: str, max_fichiers: int = 8
) -> list[tuple[str, str]]:
    mots = [
        m.lower()
        for m in re.findall(r"[\wÀ-ÿ_-]{3,}", requete or "")
        if m.lower()
        not in {
            "trouve", "cherche", "document", "fichier", "cours", "avec", "pour",
            "les", "des", "une", "sur", "dans", "qui", "est", "que", "moi", "mon", "mes",
        }
    ]
    if not mots:
        mots = [requete.strip()] if (requete or "").strip() else []
    if not mots:
        return []

    clauses = []
    params: list[str] = []
    for mot in mots[:8]:
        motif = f"%{mot}%"
        clauses.append("(chemin_fichier LIKE ? OR contenu LIKE ?)")
        params.extend([motif, motif])

    sql = (
        "SELECT chemin_fichier, contenu, "
        + " + ".join(["(CASE WHEN chemin_fichier LIKE ? OR contenu LIKE ? THEN 1 ELSE 0 END)"] * len(mots[:8]))
        + " AS score "
        "FROM index_rag WHERE " + " OR ".join(clauses) + " "
        "ORDER BY score DESC, id DESC LIMIT 120"
    )
    score_params: list[str] = []
    for mot in mots[:8]:
        motif = f"%{mot}%"
        score_params.extend([motif, motif])

    rows = conn_db.execute(sql, score_params + params).fetchall()
    resultats_par_fichier: dict[str, str] = {}
    for chemin, contenu, _score in rows:
        if not chemin:
            continue
        if chemin not in resultats_par_fichier:
            extrait = " ".join((contenu or "").split())[:220]
            resultats_par_fichier[chemin] = extrait
        if len(resultats_par_fichier) >= max_fichiers:
            break
    return list(resultats_par_fichier.items())


def verifier_et_formater_reponse_pdf(
    reponse: str, texte_source: str, pages_valides: list[int] | None = None
) -> str:
    pages_citees = [int(x) for x in re.findall(r"(?i)\bpage\s*(\d+)\b", reponse)]
    pages_ok = True
    if pages_valides and pages_citees:
        pages_ok = all(pg in pages_valides for pg in pages_citees)

    mots_rep = {
        m.lower()
        for m in re.findall(r"[A-Za-zÀ-ÿ]{5,}", reponse)
        if m.lower() not in {"document", "extrait", "résumé", "réponse", "selon", "texte", "pages", "source"}
    }
    source_lower = (texte_source or "").lower()
    if mots_rep and source_lower:
        taux_ancrage = sum(1 for m in mots_rep if m in source_lower) / len(mots_rep)
    else:
        taux_ancrage = 0.0

    if not pages_citees:
        pages_info = (
            f"Pages consultées : {', '.join(str(p) for p in pages_valides[:5])}"
            if pages_valides
            else "Référence documentaire générale"
        )
        reponse_formatee = f"{reponse}\n\n> {pages_info}"
    else:
        reponse_formatee = reponse

    if pages_ok and taux_ancrage >= 0.35 and pages_citees:
        badge = "Confiance : Haute (ancrage vérifié et pages citées)"
    elif taux_ancrage >= 0.15 or pages_ok:
        badge = "Confiance : Moyenne (vérification partielle dans l'extrait)"
    else:
        badge = "Confiance : Faible (peu de termes retrouvés directement dans l'extrait)"

    return f"{reponse_formatee}\n\n`{badge}`"