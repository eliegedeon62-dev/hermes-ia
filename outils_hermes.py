# -*- coding: utf-8 -*-
"""Outils auxiliaires d'Hermès IA : mémoire persistante, extraction multi-formats et actions fichiers."""

from __future__ import annotations

from pathlib import Path
import os
import re
import shutil
import sqlite3


def init_memoire_table(conn: sqlite3.Connection) -> None:
    """Crée la table de mémoire persistante si elle n'existe pas encore."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memoire_hermes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            regle TEXT NOT NULL UNIQUE,
            mode_origine TEXT DEFAULT 'Local',
            date_creation TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()


def enregistrer_memoire_regle(conn: sqlite3.Connection, regle: str, mode_origine: str = "Local") -> bool:
    """Enregistre une préférence ou règle durable dans SQLite."""
    texte = " ".join((regle or "").strip().split())
    if len(texte) < 3:
        return False
    init_memoire_table(conn)
    conn.execute(
        """
        INSERT OR IGNORE INTO memoire_hermes (regle, mode_origine)
        VALUES (?, ?)
        """,
        (texte[:300], mode_origine),
    )
    conn.commit()
    return True


def recuperer_memoire_active(conn: sqlite3.Connection, limite: int = 12) -> list[str]:
    """Récupère les règles actives mémorisées par l'utilisateur."""
    init_memoire_table(conn)
    rows = conn.execute(
        "SELECT regle FROM memoire_hermes ORDER BY id DESC LIMIT ?",
        (limite,),
    ).fetchall()
    return [str(r[0]) for r in rows if r and r[0]]


def detecter_et_memoriser_discret(conn: sqlite3.Connection, message_user: str, mode_origine: str = "Local") -> str | None:
    """Détecte automatiquement une demande explicite de mémorisation ('retiens que...', 'souviens-toi que...')."""
    txt = (message_user or "").strip()
    motifs = [
        r"(?i)^(?:retiens|souviens[- ]toi|mémorise|memorise|note)\s+(?:que|qu'|de)\s+(.+)$",
        r"(?i)^à\s+partir\s+de\s+maintenant\s*,\s*(.+)$",
    ]
    for motif in motifs:
        m = re.match(motif, txt)
        if m:
            regle = m.group(1).strip().rstrip(".")
            if enregistrer_memoire_regle(conn, regle, mode_origine=mode_origine):
                return regle
    return None


def extraire_texte_fichier_autonome(chemin_fichier: str, max_chars: int = 24000) -> tuple[str, str]:
    """Extrait le texte d'un fichier (PDF, DOCX, XLSX, PPTX, TXT, CSV, MD, JSON, PY)."""
    p = Path(chemin_fichier)
    if not p.exists() or not p.is_file():
        return "", f"Fichier introuvable : {chemin_fichier}"

    ext = p.suffix.lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(p))
            morceaux = []
            for idx, page in enumerate(reader.pages, start=1):
                t = (page.extract_text() or "").strip()
                if t:
                    morceaux.append(f"[Page {idx}] {t}")
                if sum(len(x) for x in morceaux) >= max_chars:
                    break
            return "\n\n".join(morceaux)[:max_chars], "OK"

        if ext == ".docx":
            from docx import Document

            doc = Document(str(p))
            lignes = [para.text.strip() for para in doc.paragraphs if para.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    cellules = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cellules:
                        lignes.append(" | ".join(cellules))
            return "\n".join(lignes)[:max_chars], "OK"

        if ext in {".xlsx", ".xlsm"}:
            from openpyxl import load_workbook

            wb = load_workbook(str(p), data_only=True)
            lignes = []
            for sheet in wb.sheetnames[:6]:
                ws = wb[sheet]
                lignes.append(f"[Feuille : {sheet}]")
                for row in ws.iter_rows(values_only=True):
                    vals = [str(v).strip() for v in row if v is not None and str(v).strip() != ""]
                    if vals:
                        lignes.append(" | ".join(vals))
                    if sum(len(x) for x in lignes) >= max_chars:
                        break
            return "\n".join(lignes)[:max_chars], "OK"

        if ext == ".pptx":
            from pptx import Presentation

            prs = Presentation(str(p))
            lignes = []
            for num_slide, slide in enumerate(prs.slides, start=1):
                textes_slide = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        txt = shape.text_frame.text.strip()
                        if txt:
                            textes_slide.append(txt)
                if textes_slide:
                    lignes.append(f"[Diapo {num_slide}] " + " / ".join(textes_slide))
                if sum(len(x) for x in lignes) >= max_chars:
                    break
            return "\n\n".join(lignes)[:max_chars], "OK"

        if ext in {".txt", ".csv", ".md", ".json", ".py", ".log"}:
            contenu = p.read_text(encoding="utf-8", errors="replace")
            return contenu[:max_chars], "OK"

        return "", f"Format non pris en charge ({ext})."
    except Exception as exc:
        return "", f"Erreur d'extraction ({p.name}) : {exc}"


def renommer_fichier_securise(source_path: str, nouveau_nom: str) -> tuple[bool, str]:
    """Renomme un fichier sur le même dossier de façon sécurisée."""
    src = Path(source_path)
    if not src.exists() or not src.is_file():
        return False, "Fichier source introuvable."
    nom_propre = re.sub(r'[\\/:*?"<>|]+', "_", (nouveau_nom or "").strip())
    if not nom_propre:
        return False, "Nom cible invalide."
    if not Path(nom_propre).suffix and src.suffix:
        nom_propre += src.suffix
    dest = src.parent / nom_propre
    if dest.exists():
        return False, f"Un fichier nommé '{dest.name}' existe déjà."
    shutil.move(str(src), str(dest))
    return True, str(dest)


def trouver_fichiers_sur_pc(motif: str, dossiers: list[Path], max_resultats: int = 30) -> list[str]:
    """Recherche des fichiers correspondant à un motif dans les dossiers autorisés."""
    terme = (motif or "").strip().lower()
    trouves: list[str] = []
    for base in dossiers:
        if not base.exists():
            continue
        for root, _, files in os.walk(base):
            for fname in files:
                if not terme or terme in fname.lower():
                    trouves.append(os.path.join(root, fname))
                    if len(trouves) >= max_resultats:
                        return trouves
    return trouves


def executer_outil_cloud(conn_db: sqlite3.Connection, nom_outil: str, argument: str = "") -> str:
    """Exécute un outil texte déclenché par une ligne ACTION: nom | argument."""
    outil = (nom_outil or "").strip().lower()
    arg = (argument or "").strip()

    if outil == "memoriser_regle":
        if not arg:
            return "Aucune règle fournie à mémoriser."
        ok = enregistrer_memoire_regle(conn_db, arg, mode_origine="Cloud")
        return f"Règle mémorisée : {arg}" if ok else "Impossible d'enregistrer cette règle."

    if outil == "rechercher_fichier":
        if not arg:
            return "Précise un mot-clé ou un nom de fichier à rechercher."
        rows = conn_db.execute(
            "SELECT DISTINCT fichier_nom, page FROM chunks_pdf WHERE contenu LIKE ? OR fichier_nom LIKE ? LIMIT 12",
            (f"%{arg}%", f"%{arg}%"),
        ).fetchall()
        if not rows:
            return f"Aucun document indexé ne correspond à '{arg}'."
        return "Documents trouvés : " + ", ".join(f"{r[0]} (p.{r[1]})" for r in rows)

    return f"Action non autorisée ou inconnue : {outil}"


def analyser_et_executer_action_cloud(conn_db: sqlite3.Connection, texte_reponse: str) -> tuple[bool, str]:
    """Détecte et exécute une instruction ACTION: dans la réponse modèle."""
    for ligne in (texte_reponse or "").splitlines():
        s = ligne.strip()
        if s.upper().startswith("ACTION:"):
            contenu = s.split(":", 1)[1].strip()
            if "|" in contenu:
                nom_outil, argument = contenu.split("|", 1)
            else:
                nom_outil, argument = contenu, ""
            return True, executer_outil_cloud(conn_db, nom_outil, argument)
    return False, texte_reponse


def preparer_texte_vocal(texte: str, max_chars: int = 1800) -> str:
    import re
    if not texte:
        return ""
    propre = str(texte)
    propre = re.sub(r"```[\s\S]*?```", " bloc de code omis. ", propre)
    propre = re.sub(r"`([^`]*)`", r"\1", propre)
    propre = re.sub(r"^\s*>\s*Pages consult?es\s*:.*$", "", propre, flags=re.MULTILINE)
    propre = re.sub(r"^\s*Confiance\s*:.*$", "", propre, flags=re.MULTILINE)
    propre = re.sub(r"[#*_~]+", " ", propre)
    propre = re.sub(r"\s+", " ", propre).strip()
    if len(propre) > max_chars:
        propre = propre[:max_chars].rsplit(" ", 1)[0] + ". Suite tronqu?e pour la lecture vocale."
    return propre


def lire_texte_a_haute_voix(texte: str, debit: int = 0) -> tuple[bool, str]:
    import os
    import subprocess
    import tempfile

    texte_propre = preparer_texte_vocal(texte)
    if not texte_propre:
        return False, "Aucun texte ? lire."

    debit = max(-10, min(10, int(debit)))
    script_ps = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {debit}; "
        "$s.Volume = 100; "
        "$txt = Get-Content -Path $env:HERMES_TTS_FILE -Raw -Encoding UTF8; "
        "$s.Speak($txt)"
    )

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(texte_propre)
            tmp_path = f.name

        env = os.environ.copy()
        env["HERMES_TTS_FILE"] = tmp_path
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                script_ps,
            ],
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True, "Lecture ? haute voix d?marr?e."
    except Exception as exc:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False, f"Erreur synth?se vocale : {exc}"
