from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import duckdb
import yaml

from src.ontology.parts_brief import build_parts_brief_tables


def _resolve_repo_paths() -> tuple[Path, Path]:
    here = Path(__file__).resolve()
    for parent in here.parents:
        silver = parent / "data" / "curated" / "silver"
        ont = parent / "data" / "ontologies"
        if silver.exists():
            return silver, ont
    return Path("data/curated/silver"), Path("data/ontologies")


def build_ontology_database(
    silver_dir: Path | None = None,
    ontology_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Build the read-only-sourced DuckDB Graph Ontology environment.

    Reads strictly from Silver Parquet files (`data/curated/silver/`) and YAML ontology
    definitions (`data/ontologies/*.yaml`). Never modifies `data/raw/`.
    """
    default_silver, default_ont = _resolve_repo_paths()
    s_dir = Path(silver_dir or default_silver)
    o_dir = Path(ontology_dir or default_ont)
    o_dir.mkdir(parents=True, exist_ok=True)
    target_db = Path(db_path or (o_dir / "brevane_ontology.duckdb"))

    con = duckdb.connect(str(target_db))

    # 1. Load YAML ontology specs into ontology_definitions table
    con.execute(
        """
        CREATE OR REPLACE TABLE ontology_definitions (
            ontology_file VARCHAR,
            ontology_name VARCHAR,
            scope VARCHAR,
            payload_json VARCHAR
        )
        """
    )
    for yml_path in sorted(o_dir.glob("*.yaml")):
        doc = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
        con.execute(
            "INSERT INTO ontology_definitions VALUES (?, ?, ?, ?)",
            [
                yml_path.name,
                str(doc.get("ontology", yml_path.stem)),
                str(doc.get("scope", "general")),
                json.dumps(doc, ensure_ascii=False),
            ],
        )

    def pq(name: str) -> str:
        return (s_dir / f"{name}.parquet").as_posix()

    # 2. Canonical Node Tables
    # 2a. node_client (Unified Paris Sellsy + Lyon EBP source accounts)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_client AS
        SELECT
            'CAN-' || id_client AS canonical_id,
            id_client AS client_ref,
            'Gennevilliers' AS branch,
            raison_sociale AS name,
            enseigne_groupe AS group_brand,
            CASE segment
                WHEN 'Restauration rapide' THEN 'Restauration (rapide / collective)'
                WHEN 'Restauration collective' THEN 'Restauration (rapide / collective)'
                ELSE COALESCE(segment, 'Non renseigné')
            END AS segment,
            adresse AS address,
            CAST(code_postal AS VARCHAR) AS postal_code,
            SUBSTR(CAST(code_postal AS VARCHAR), 1, 2) AS dept,
            ville AS city,
            CASE
                WHEN SUBSTR(CAST(code_postal AS VARCHAR), 1, 2) = '75' THEN 'Paris (75)'
                WHEN SUBSTR(CAST(code_postal AS VARCHAR), 1, 2) IN ('92','93','94') THEN 'Petite Couronne (92-94)'
                WHEN SUBSTR(CAST(code_postal AS VARCHAR), 1, 2) IN ('77','78','91','95') THEN 'Grande Couronne (77/78/91/95)'
                WHEN SUBSTR(CAST(code_postal AS VARCHAR), 1, 2) = '69' THEN 'Lyon Métropole (69)'
                ELSE 'Other'
            END AS region,
            REPLACE(CAST(siret AS VARCHAR), ' ', '') AS siret_norm,
            telephone AS phone,
            email AS email,
            contact_principal AS contact_name,
            commercial_id AS advisor_rep,
            TRY_CAST(date_creation AS DATE) AS created_date,
            (statut = 'actif') AS is_active,
            CAST(NULL AS DOUBLE) AS credit_limit_eur,
            'clients_idf_sellsy:' || id_client AS source_ref
        FROM read_parquet('{pq("clients_idf_sellsy")}')
        UNION ALL
        SELECT
            'CAN-' || Code AS canonical_id,
            Code AS client_ref,
            'Vénissieux' AS branch,
            Nom AS name,
            CAST(NULL AS VARCHAR) AS group_brand,
            CASE Catégorie
                WHEN 'RESTAURANT' THEN 'Restaurant indépendant'
                WHEN 'CAFÉ-BAR-BRASSERIE' THEN 'Café-bar-brasserie'
                WHEN 'BOULANGERIE-PÂTISSERIE' THEN 'Boulangerie-pâtisserie'
                WHEN 'RESTAURATION' THEN 'Restauration (rapide / collective)'
                WHEN 'SUPÉRETTE' THEN 'Supérette / commerce alimentaire'
                WHEN 'HÔTEL' THEN 'Hôtel'
                WHEN 'TRAITEUR' THEN 'Traiteur / laboratoire'
                ELSE COALESCE(Catégorie, 'Non renseigné')
            END AS segment,
            "Adresse 1" AS address,
            CAST(CP AS VARCHAR) AS postal_code,
            SUBSTR(CAST(CP AS VARCHAR), 1, 2) AS dept,
            Ville AS city,
            CASE
                WHEN SUBSTR(CAST(CP AS VARCHAR), 1, 2) = '69' THEN 'Lyon Métropole (69)'
                ELSE 'Other'
            END AS region,
            REPLACE(CAST(Siret AS VARCHAR), ' ', '') AS siret_norm,
            "Tél" AS phone,
            CAST(NULL AS VARCHAR) AS email,
            CAST(NULL AS VARCHAR) AS contact_name,
            "Représentant" AS advisor_rep,
            CASE
                WHEN LENGTH("Date création") <= 8 THEN TRY_STRPTIME("Date création", '%d/%m/%y')::DATE
                ELSE TRY_STRPTIME("Date création", '%d/%m/%Y')::DATE
            END AS created_date,
            (Actif = 'Oui') AS is_active,
            CAST("Encours autorisé" AS DOUBLE) AS credit_limit_eur,
            'clients_lyon_ebp:' || Code AS source_ref
        FROM read_parquet('{pq("clients_lyon_ebp")}')
        """
    )

    # 2a-bis. Fused CRM (v1.1): client_crosswalk & node_client_master
    # Deterministic 2-rule merge (1. SAME_SIRET, 2. SAME_PHONE_AND_ADDRESS without conflicting SIRET)
    rows_cli = con.execute(
        """
        SELECT client_ref, branch, name, group_brand, segment, address, postal_code, city,
               siret_norm, contact_name, phone, email, advisor_rep, created_date, is_active,
               credit_limit_eur
        FROM node_client
        ORDER BY client_ref
        """
    ).fetchall()

    def _norm_txt(val: Any) -> str:
        return " ".join(str(val or "").strip().lower().split())

    def _norm_phone(val: Any) -> str:
        return "".join(ch for ch in str(val or "") if ch.isdigit())

    parent = {r[0]: r[0] for r in rows_cli}
    rule_for: dict[str, str] = {}

    def _find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: str, b: str, rule: str) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            keep, drop = (ra, rb) if ra < rb else (rb, ra)
            parent[drop] = keep
            rule_for[drop] = rule
            rule_for.setdefault(keep, rule)

    by_siret: dict[str, list[str]] = {}
    by_pa: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for r in rows_cli:
        cid, _, _, _, _, addr, cp, _, siret, _, phone, *_ = r
        s_clean = str(siret or "").strip()
        if s_clean and s_clean != "None":
            by_siret.setdefault(s_clean, []).append(cid)
        ph = _norm_phone(phone)
        ad = _norm_txt(addr)
        zp = str(cp or "").strip()
        if ph and ad and zp:
            by_pa.setdefault((ph, ad, zp), []).append((cid, s_clean))

    for _s, cids in by_siret.items():
        if len(cids) > 1:
            for other in cids[1:]:
                _union(cids[0], other, "SAME_SIRET")

    for _k, items in by_pa.items():
        if len(items) > 1:
            sirets_present = {s for _, s in items if s and s != "None"}
            if len(sirets_present) <= 1:
                base_cid = items[0][0]
                for other_cid, _ in items[1:]:
                    _union(base_cid, other_cid, "SAME_PHONE_AND_ADDRESS")

    roots = sorted({_find(r[0]) for r in rows_cli})
    root_to_master = {rt: f"BRV-{idx:05d}" for idx, rt in enumerate(roots, start=1)}

    con.execute(
        """
        CREATE OR REPLACE TABLE client_crosswalk (
            source_account_id VARCHAR,
            source_system VARCHAR,
            master_id VARCHAR,
            match_rule VARCHAR,
            approval_status VARCHAR,
            approved_by VARCHAR,
            approved_at VARCHAR
        )
        """
    )
    cw_rows = []
    for r in rows_cli:
        cid, branch = r[0], r[1]
        rt = _find(cid)
        mid = root_to_master[rt]
        mrule = rule_for.get(cid, "SINGLE_ACCOUNT")
        status = "pending_review" if mrule == "SAME_PHONE_AND_ADDRESS" else "approved"
        cw_rows.append(
            (
                cid,
                "Sellsy" if branch == "Gennevilliers" else "EBP",
                mid,
                mrule,
                status,
                "system_deterministic" if status == "approved" else None,
                "2026-12-19" if status == "approved" else None,
            )
        )
    con.executemany("INSERT INTO client_crosswalk VALUES (?, ?, ?, ?, ?, ?, ?)", cw_rows)

    con.execute(
        """
        CREATE OR REPLACE TABLE node_client_master AS
        SELECT
            cw.master_id,
            FIRST(c.name ORDER BY c.client_ref) AS name,
            FIRST(c.group_brand ORDER BY c.client_ref) FILTER (WHERE c.group_brand IS NOT NULL) AS group_brand,
            FIRST(c.segment ORDER BY c.client_ref) AS segment,
            FIRST(c.address ORDER BY c.client_ref) AS address,
            FIRST(c.postal_code ORDER BY c.client_ref) AS postal_code,
            FIRST(c.city ORDER BY c.client_ref) AS city,
            CASE
                WHEN COUNT(DISTINCT c.branch) > 1 THEN 'Paris+Lyon'
                ELSE FIRST(c.branch)
            END AS branch,
            FIRST(c.siret_norm ORDER BY c.client_ref) FILTER (WHERE c.siret_norm IS NOT NULL) AS siret_norm,
            FIRST(c.contact_name ORDER BY c.client_ref) FILTER (WHERE c.contact_name IS NOT NULL) AS contact_name,
            FIRST(c.phone ORDER BY c.client_ref) FILTER (WHERE c.phone IS NOT NULL) AS phone,
            FIRST(c.email ORDER BY c.client_ref) FILTER (WHERE c.email IS NOT NULL) AS email,
            CASE
                WHEN FIRST(c.email) FILTER (WHERE c.email IS NOT NULL) IS NOT NULL THEN 'verified'
                ELSE 'missing'
            END AS email_status,
            FIRST(c.advisor_rep ORDER BY c.client_ref) AS advisor_rep,
            MIN(c.created_date) AS created_date,
            BOOL_OR(c.is_active) AS is_active,
            MAX(c.credit_limit_eur) AS credit_limit_eur,
            COUNT(*) AS account_count
        FROM node_client c
        JOIN client_crosswalk cw ON c.client_ref = cw.source_account_id
        GROUP BY cw.master_id
        """
    )

    # 2b. node_employee (HR)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_employee AS
        SELECT
            matricule AS employee_id,
            prenom || ' ' || nom AS full_name,
            initiales AS initials,
            poste AS role,
            service AS department,
            site AS branch,
            manager AS manager_id,
            TRY_CAST(date_entree AS DATE) AS hire_date,
            TRY_CAST(date_sortie AS DATE) AS exit_date,
            (date_sortie IS NULL) AS is_active,
            contrat AS contract_type,
            temps_travail_pct AS fte_pct,
            niveau_technique AS tech_level,
            cout_annuel_charge_tranche AS cost_band,
            email,
            'salaries:' || matricule AS source_ref
        FROM read_parquet('{pq("salaries")}')
        """
    )

    # 2c. node_equipment
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_equipment AS
        SELECT
            equipement_id,
            client_ref,
            agence AS branch,
            type AS equipment_type,
            marque AS brand,
            modele AS model,
            TRY_CAST(date_mise_en_service AS DATE) AS commissioned_date,
            (vendu_par_brevane = 'oui') AS sold_by_brevane,
            fluide AS refrigerant,
            TRY_CAST(REPLACE(CAST(charge_kg AS VARCHAR), ',', '.') AS DOUBLE) AS charge_kg,
            contrat_id,
            TRY_CAST(dernier_controle_etancheite AS DATE) AS last_leak_check,
            localisation AS location,
            'parc_equipements:' || equipement_id AS source_ref
        FROM read_parquet('{pq("parc_equipements")}')
        """
    )

    # 2d. node_contract
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_contract AS
        SELECT
            contrat_id,
            client_ref,
            CASE WHEN client_ref LIKE 'CLI-%' THEN 'Gennevilliers' ELSE 'Vénissieux' END AS branch,
            formule AS tier,
            TRY_CAST(date_debut AS DATE) AS start_date,
            TRY_CAST(date_fin AS DATE) AS end_date,
            TRY_CAST(dernier_renouvellement AS DATE) AS last_renewal_date,
            reconduction AS renewal_clause,
            CAST(prix_annuel_ht AS DOUBLE) AS annual_ht_eur,
            CAST(nb_equipements AS INTEGER) AS declared_equipment_count,
            statut AS status,
            'contrats_maintenance:' || contrat_id AS source_ref
        FROM read_parquet('{pq("contrats_maintenance")}')
        """
    )

    # 2e. node_operation (Unified IDF + Lyon historical + Dec 1-5 planned)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_operation AS
        SELECT
            intervention_id AS operation_id,
            'Gennevilliers' AS branch,
            client_ref,
            equipement_id,
            contrat_id,
            technicien AS technician_ref,
            type AS op_type,
            priorite AS priority,
            CASE statut
                WHEN 'terminee' THEN 'completed'
                WHEN 'client_absent' THEN 'client_absent'
                ELSE 'cancelled'
            END AS status,
            CASE resultat
                WHEN 'resolu' THEN 'resolved'
                WHEN 'piece_a_commander' THEN 'part_to_order'
                WHEN 'non_resolu' THEN 'unresolved'
                WHEN 'devis_a_faire' THEN 'quote_required'
                ELSE 'unknown'
            END AS result,
            canal AS channel,
            rapport AS report_mode,
            code_panne AS fault_code,
            TRY_CAST(SUBSTR(CAST(date_demande AS VARCHAR), 1, 10) AS DATE) AS request_date,
            CAST(trajet_min AS DOUBLE) AS travel_min,
            CAST(duree_sur_site_min AS DOUBLE) AS on_site_min,
            'interventions_idf:' || intervention_id AS source_ref,
            symptome_client AS symptom_text,
            compte_rendu AS report_text,
            CAST(NULL AS VARCHAR) AS machine_text
        FROM read_parquet('{pq("interventions_idf")}')
        UNION ALL
        SELECT
            "N° bon" AS operation_id,
            'Vénissieux' AS branch,
            "Code client" AS client_ref,
            CAST(NULL AS VARCHAR) AS equipement_id,
            CAST(NULL AS VARCHAR) AS contrat_id,
            Tech AS technician_ref,
            CASE Type
                WHEN 'DEP' THEN 'depannage'
                WHEN 'RETOUR' THEN 'revisite'
                WHEN 'PREV' THEN 'preventive'
                WHEN 'CTRL FLUIDE' THEN 'controle_etancheite'
                WHEN 'INSTAL' THEN 'installation'
                WHEN 'VISITE' THEN 'visite_devis'
                ELSE LOWER(COALESCE(Type, 'other'))
            END AS op_type,
            COALESCE(Prio, 'P3') AS priority,
            CASE Etat
                WHEN 'TERMINEE' THEN 'completed'
                WHEN 'CLIENT ABSENT' THEN 'client_absent'
                ELSE 'cancelled'
            END AS status,
            CASE "Résultat"
                WHEN 'resolu' THEN 'resolved'
                WHEN 'piece a commander' THEN 'part_to_order'
                WHEN 'non resolu' THEN 'unresolved'
                WHEN 'devis a faire' THEN 'quote_required'
                ELSE 'unknown'
            END AS result,
            COALESCE(Canal, 'unknown') AS channel,
            'papier' AS report_mode,
            CAST(NULL AS VARCHAR) AS fault_code,
            TRY_STRPTIME(SUBSTR(CAST("Date demande" AS VARCHAR), 1, 10), '%d/%m/%Y')::DATE AS request_date,
            CAST(NULL AS DOUBLE) AS travel_min,
            CAST(NULL AS DOUBLE) AS on_site_min,
            'interventions_lyon:' || "N° bon" AS source_ref,
            "Panne signalée" AS symptom_text,
            Observations AS report_text,
            "Matériel" AS machine_text
        FROM read_parquet('{pq("interventions_lyon")}')
        UNION ALL
        SELECT
            planif_id AS operation_id,
            agence AS branch,
            client_ref,
            equipement_id,
            CAST(NULL AS VARCHAR) AS contrat_id,
            technicien AS technician_ref,
            type AS op_type,
            priorite AS priority,
            statut AS status,
            'planned' AS result,
            'dispatch' AS channel,
            'app' AS report_mode,
            piece_attendue AS fault_code,
            TRY_CAST(date_prevue AS DATE) AS request_date,
            CAST(NULL AS DOUBLE) AS travel_min,
            CAST(NULL AS DOUBLE) AS on_site_min,
            'interventions_planifiees:' || planif_id AS source_ref,
            CAST(NULL AS VARCHAR) AS symptom_text,
            notes_dispatch AS report_text,
            CAST(NULL AS VARCHAR) AS machine_text
        FROM read_parquet('{pq("interventions_planifiees")}')
        """
    )

    # 2f. node_quote
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_quote AS
        SELECT
            devis_id AS quote_id,
            agence AS branch,
            client_ref,
            TRY_CAST(date_demande AS DATE) AS date_demande,
            TRY_CAST(date_envoi AS DATE) AS date_envoi,
            TRY_CAST(date_reponse AS DATE) AS date_reponse,
            DATEDIFF('day', TRY_CAST(date_demande AS DATE), TRY_CAST(date_envoi AS DATE)) AS days_to_send,
            origine AS origin,
            objet AS object_label,
            CAST(montant_ht AS DOUBLE) AS amount_ht_eur,
            statut AS status,
            redige_par AS drafted_by,
            intervention_liee AS linked_operation_id,
            'devis:' || devis_id AS source_ref
        FROM read_parquet('{pq("devis")}')
        """
    )

    # 2g. node_invoice (Unified IDF Sage + Lyon EBP + recovery of 961 missing Paris client_refs)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_invoice AS
        WITH unique_name AS (
            SELECT LOWER(TRIM(name)) AS lname, MIN(client_ref) AS client_ref
            FROM node_client
            GROUP BY LOWER(TRIM(name))
            HAVING COUNT(*) = 1
        ),
        idf_raw AS (
            SELECT
                f.numero AS invoice_id,
                'Gennevilliers' AS branch,
                COALESCE(
                    f.client_ref,
                    op.client_ref,
                    ct.client_ref,
                    un.client_ref
                ) AS client_ref,
                f.intervention_id AS operation_id,
                f.contrat_id,
                LOWER(f.nature) AS nature,
                TRY_CAST(f.date_facture AS DATE) AS invoice_date,
                TRY_CAST(f.date_echeance AS DATE) AS due_date,
                TRY_CAST(f.date_reglement AS DATE) AS paid_date,
                CAST(f.montant_ht AS DOUBLE) AS amount_ht_eur,
                CAST(f.montant_ttc AS DOUBLE) AS amount_ttc_eur,
                COALESCE(CAST(f.nb_relances AS INTEGER), 0) AS reminders,
                'factures_idf_sage:' || f.numero AS source_ref
            FROM read_parquet('{pq("factures_idf_sage")}') f
            LEFT JOIN node_operation op ON f.intervention_id = op.operation_id
            LEFT JOIN node_contract ct ON f.contrat_id = ct.contrat_id
            LEFT JOIN unique_name un ON LOWER(TRIM(f.client_libelle)) = un.lname
        ),
        all_inv AS (
            SELECT * FROM idf_raw
            UNION ALL
            SELECT
                "N° pièce" AS invoice_id,
                'Vénissieux' AS branch,
                "Code client" AS client_ref,
                "Réf. bon" AS operation_id,
                CAST(NULL AS VARCHAR) AS contrat_id,
                LOWER(Nature) AS nature,
                CASE
                    WHEN LENGTH(Date) <= 8 THEN TRY_STRPTIME(Date, '%d/%m/%y')::DATE
                    ELSE TRY_STRPTIME(Date, '%d/%m/%Y')::DATE
                END AS invoice_date,
                CASE
                    WHEN LENGTH("Echéance") <= 8 THEN TRY_STRPTIME("Echéance", '%d/%m/%y')::DATE
                    ELSE TRY_STRPTIME("Echéance", '%d/%m/%Y')::DATE
                END AS due_date,
                CASE
                    WHEN "Réglée le" IS NULL THEN NULL
                    WHEN LENGTH("Réglée le") <= 8 THEN TRY_STRPTIME("Réglée le", '%d/%m/%y')::DATE
                    ELSE TRY_STRPTIME("Réglée le", '%d/%m/%Y')::DATE
                END AS paid_date,
                CAST("Total HT" AS DOUBLE) AS amount_ht_eur,
                CAST("Total TTC" AS DOUBLE) AS amount_ttc_eur,
                COALESCE(CAST(Relances AS INTEGER), 0) AS reminders,
                'factures_lyon_ebp:' || "N° pièce" AS source_ref
            FROM read_parquet('{pq("factures_lyon_ebp")}')
        )
        SELECT a.*, cw.master_id
        FROM all_inv a
        LEFT JOIN client_crosswalk cw ON a.client_ref = cw.source_account_id
        """
    )

    # 2h. node_interaction (Aircall calls)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_interaction AS
        SELECT
            'CALL-' || CAST(ROW_NUMBER() OVER () AS VARCHAR) AS interaction_id,
            'phone' AS channel,
            file AS queue_name,
            CASE WHEN file LIKE '%Lyon%' THEN 'Vénissieux' ELSE 'Gennevilliers' END AS branch,
            client_ref,
            agent AS employee_id,
            motif,
            (decroche = 'oui') AS answered,
            CAST(attente_s AS INTEGER) AS wait_seconds,
            CAST(duree_s AS INTEGER) AS duration_seconds,
            TRY_CAST(SUBSTR(CAST(date_heure AS VARCHAR), 1, 10) AS DATE) AS interaction_date,
            'appels_aircall:' || CAST(ROW_NUMBER() OVER () AS VARCHAR) AS source_ref
        FROM read_parquet('{pq("appels_aircall")}')
        """
    )

    # 2i. node_part & node_warranty & stock_vehicules
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_part AS
        SELECT
            c.ref AS part_ref,
            c.libelle AS label,
            c.famille AS family,
            c.marque AS brand,
            CAST(c.prix_achat_ht AS DOUBLE) AS buy_ht_eur,
            CAST(c.prix_vente_ht AS DOUBLE) AS sell_ht_eur,
            COALESCE(m.stock_gennevilliers, 0) AS stock_idf,
            COALESCE(m.stock_venissieux, 0) AS stock_lyon,
            COALESCE(m.seuil_reappro, 0) AS reorder_threshold,
            'catalogue_pieces:' || c.ref AS source_ref
        FROM read_parquet('{pq("catalogue_pieces")}') c
        LEFT JOIN read_parquet('{pq("stock_magasins")}') m ON c.ref = m.ref
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_van_stock AS
        SELECT
            technicien AS employee_id,
            ref AS part_ref,
            CAST(quantite AS INTEGER) AS qty_on_hand,
            CAST(quantite_cible_kit AS INTEGER) AS qty_target,
            (quantite < quantite_cible_kit) AS is_below_target
        FROM read_parquet('{pq("stock_vehicules")}')
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_parts_used AS
        SELECT
            intervention_id AS operation_id,
            ref_piece AS part_ref,
            CAST(quantite AS INTEGER) AS qty_used,
            origine AS part_origin
        FROM read_parquet('{pq("pieces_utilisees")}')
        """
    )
    con.execute(
        f"""
        CREATE OR REPLACE TABLE node_warranty AS
        SELECT
            demande_id AS warranty_id,
            intervention_id AS operation_id,
            equipement_id,
            fabricant AS manufacturer,
            ref_piece AS part_ref,
            TRY_CAST(date_demande AS DATE) AS claim_date,
            CAST(montant_reclame_ht AS DOUBLE) AS claimed_ht_eur,
            statut AS status,
            COALESCE(CAST(avoir_ht AS DOUBLE), 0.0) AS credited_ht_eur,
            saisi_par AS employee_id,
            'garanties_constructeur:' || demande_id AS source_ref
        FROM read_parquet('{pq("garanties_constructeur")}')
        """
    )

    # 2j. v1.1 Link Tables: operation_equipment_link & quote_invoice_link & node_message
    con.execute(
        f"""
        CREATE OR REPLACE TABLE operation_equipment_link AS
        WITH idf_links AS (
            SELECT
                o.operation_id,
                o.equipement_id,
                cw.master_id,
                'direct_id' AS method,
                CAST(NULL AS VARCHAR) AS description_text
            FROM node_operation o
            LEFT JOIN client_crosswalk cw ON o.client_ref = cw.source_account_id
            WHERE o.equipement_id IS NOT NULL
        ),
        lyon_candidates AS (
            SELECT
                l."N° bon" AS operation_id,
                cw.master_id,
                l."Matériel" AS description_text,
                e.equipement_id
            FROM read_parquet('{pq("interventions_lyon")}') l
            LEFT JOIN client_crosswalk cw ON l."Code client" = cw.source_account_id
            JOIN node_equipment e ON e.client_ref = l."Code client"
            WHERE l."Matériel" IS NOT NULL
              AND LOWER(l."Matériel") LIKE '%' || LOWER(SPLIT_PART(e.equipment_type, ' ', 1)) || '%'
        ),
        lyon_unique AS (
            SELECT
                operation_id,
                MIN(equipement_id) AS equipement_id,
                MIN(master_id) AS master_id,
                'lyon_unique_machine_match' AS method,
                MIN(description_text) AS description_text
            FROM lyon_candidates
            GROUP BY operation_id
            HAVING COUNT(DISTINCT equipement_id) = 1
        )
        SELECT * FROM idf_links
        UNION ALL
        SELECT * FROM lyon_unique
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE quote_invoice_link AS
        SELECT
            q.quote_id,
            MIN(i.invoice_id) AS invoice_id,
            cw.master_id,
            'master_id_amount_match' AS method
        FROM node_quote q
        JOIN client_crosswalk cw ON q.client_ref = cw.source_account_id
        JOIN node_invoice i ON i.master_id = cw.master_id
        WHERE q.status = 'accepte'
          AND q.object_label NOT ILIKE 'Contrat%'
          AND ABS(i.amount_ht_eur - q.amount_ht_eur) <= GREATEST(50.0, q.amount_ht_eur * 0.05)
        GROUP BY q.quote_id, cw.master_id
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE node_message AS
        SELECT
            interaction_id AS message_id,
            channel,
            CAST(interaction_date AS TIMESTAMP) AS sent_at,
            'client_or_agent' AS sender_role,
            client_ref,
            CAST(NULL AS VARCHAR) AS operation_id,
            COALESCE(motif, 'other') AS message_type,
            source_ref
        FROM node_interaction
        """
    )

    # 3. Canonical Graph Edge Table (DuckDB Property-Graph Representation)
    con.execute(
        """
        CREATE OR REPLACE TABLE graph_edge AS
        SELECT 'SourceAccount' AS src_type, source_account_id AS src_id, 'ACCOUNT_MERGED_INTO' AS rel_type,
               'Client' AS dst_type, master_id AS dst_id, source_system AS branch, 1.0 AS weight,
               'client_crosswalk:' || source_account_id AS source_ref
        FROM client_crosswalk
        UNION ALL
        SELECT 'Client' AS src_type, client_ref AS src_id, 'CLIENT_HAS_CONTRACT' AS rel_type,
               'Contract' AS dst_type, contrat_id AS dst_id, branch, annual_ht_eur AS weight, source_ref
        FROM node_contract
        UNION ALL
        SELECT 'Client', client_ref, 'CLIENT_HAS_EQUIPMENT', 'Equipment', equipement_id, branch, 1.0, source_ref
        FROM node_equipment
        UNION ALL
        SELECT 'Contract', contrat_id, 'CONTRACT_COVERS_EQUIPMENT', 'Equipment', equipement_id, branch, 1.0, source_ref
        FROM node_equipment WHERE contrat_id IS NOT NULL
        UNION ALL
        SELECT 'Client', client_ref, 'CLIENT_HAS_OPERATION', 'Operation', operation_id, branch, 1.0, source_ref
        FROM node_operation
        UNION ALL
        SELECT 'Operation', operation_id, 'OPERATION_ABOUT_EQUIPMENT', 'Equipment', equipement_id, 'ALL', 1.0, 'operation_equipment_link:' || operation_id
        FROM operation_equipment_link
        UNION ALL
        SELECT 'Client', client_ref, 'CLIENT_HAS_QUOTE', 'Quote', quote_id, branch, amount_ht_eur, source_ref
        FROM node_quote
        UNION ALL
        SELECT 'Operation', linked_operation_id, 'OPERATION_PRODUCES_QUOTE', 'Quote', quote_id, branch, amount_ht_eur, source_ref
        FROM node_quote WHERE linked_operation_id IS NOT NULL
        UNION ALL
        SELECT 'Quote', quote_id, 'QUOTE_WON_AS_INVOICE', 'Invoice', invoice_id, 'ALL', 1.0, 'quote_invoice_link:' || quote_id
        FROM quote_invoice_link
        UNION ALL
        SELECT 'Client', client_ref, 'CLIENT_HAS_INVOICE', 'Invoice', invoice_id, branch, amount_ht_eur, source_ref
        FROM node_invoice
        UNION ALL
        SELECT 'Operation', operation_id, 'OPERATION_BILLED_BY', 'Invoice', invoice_id, branch, amount_ht_eur, source_ref
        FROM node_invoice WHERE operation_id IS NOT NULL
        UNION ALL
        SELECT 'Operation', operation_id, 'OPERATION_HAS_WARRANTY', 'Warranty', warranty_id, 'ALL', claimed_ht_eur, source_ref
        FROM node_warranty WHERE operation_id IS NOT NULL
        """
    )

    # 4. Internal Metadata Metrics Views
    con.execute(
        """
        CREATE OR REPLACE VIEW v_metric_payment_chasing AS
        SELECT
            i.invoice_id,
            i.branch,
            i.client_ref,
            c.name AS client_name,
            c.segment,
            c.phone,
            c.email,
            i.nature,
            i.invoice_date,
            i.due_date,
            DATEDIFF('day', i.due_date, DATE '2026-12-01') AS days_overdue,
            i.amount_ht_eur,
            i.amount_ttc_eur,
            i.reminders,
            i.source_ref
        FROM node_invoice i
        LEFT JOIN node_client c ON i.client_ref = c.client_ref
        WHERE i.paid_date IS NULL
          AND i.due_date < DATE '2026-12-01'
        ORDER BY days_overdue DESC, i.amount_ht_eur DESC
        """
    )

    con.execute(
        """
        CREATE OR REPLACE VIEW v_metric_unbilled_operations AS
        SELECT
            o.operation_id,
            o.branch,
            o.client_ref,
            c.name AS client_name,
            o.op_type,
            o.priority,
            o.report_mode,
            o.request_date,
            o.technician_ref,
            o.source_ref
        FROM node_operation o
        LEFT JOIN node_invoice i ON o.operation_id = i.operation_id
        LEFT JOIN node_client c ON o.client_ref = c.client_ref
        WHERE o.status = 'completed'
          AND o.op_type IN ('depannage', 'revisite', 'installation')
          AND o.contrat_id IS NULL
          AND i.invoice_id IS NULL
        """
    )

    con.execute(
        """
        CREATE OR REPLACE VIEW v_metric_quote_funnel AS
        SELECT
            branch,
            origin,
            status,
            COUNT(*) AS quote_count,
            ROUND(SUM(amount_ht_eur), 2) AS total_ht_eur,
            ROUND(AVG(days_to_send), 2) AS avg_days_to_send
        FROM node_quote
        GROUP BY branch, origin, status
        """
    )

    con.execute(
        """
        CREATE OR REPLACE VIEW v_metric_technician_workload AS
        SELECT
            e.employee_id,
            e.full_name,
            e.initials,
            e.branch,
            e.role,
            e.department,
            e.tech_level,
            e.is_active,
            COALESCE(v.below_target_parts, 0) AS van_parts_below_target,
            COALESCE(p.planned_next_5d, 0) AS planned_jobs_next_5d
        FROM node_employee e
        LEFT JOIN (
            SELECT employee_id, SUM(CASE WHEN is_below_target THEN 1 ELSE 0 END) AS below_target_parts
            FROM node_van_stock GROUP BY employee_id
        ) v ON e.employee_id = v.employee_id
        LEFT JOIN (
            SELECT technician_ref, COUNT(*) AS planned_next_5d
            FROM node_operation WHERE result = 'planned' GROUP BY technician_ref
        ) p ON e.employee_id = p.technician_ref
        """
    )

    con.execute(
        """
        CREATE OR REPLACE VIEW v_metric_branch_kpis AS
        SELECT
            i.branch,
            COUNT(*) AS total_invoices,
            ROUND(SUM(i.amount_ht_eur), 2) AS total_billed_ht_eur,
            ROUND(AVG(DATEDIFF('day', i.invoice_date, i.paid_date)), 1) AS avg_dso_days,
            SUM(CASE WHEN i.paid_date IS NULL THEN 1 ELSE 0 END) AS unpaid_invoice_count,
            ROUND(SUM(CASE WHEN i.paid_date IS NULL THEN i.amount_ht_eur ELSE 0 END), 2) AS unpaid_ht_eur
        FROM node_invoice i
        GROUP BY i.branch
        """
    )

    # 5. Nisma Research Deterministic Views (Claude-Code-Nisma-v1.0.pdf)
    # 5a. 4-Group Payment-Chasing Segmentation + Lyon Credit Limit Breach
    con.execute(
        """
        CREATE OR REPLACE VIEW v_nisma_debtor_4_groups AS
        WITH overdue AS (
            SELECT
                client_ref,
                COUNT(*) AS overdue_invoice_count,
                ROUND(SUM(amount_ttc_eur), 2) AS overdue_ttc_eur,
                ROUND(SUM(amount_ht_eur), 2) AS overdue_ht_eur,
                MAX(DATEDIFF('day', due_date, DATE '2026-12-01')) AS max_days_overdue,
                SUM(CASE WHEN reminders = 0 THEN 1 ELSE 0 END) AS never_chased_count
            FROM node_invoice
            WHERE paid_date IS NULL
              AND due_date < DATE '2026-12-01'
              AND client_ref IS NOT NULL
            GROUP BY client_ref
        ),
        pay_hist AS (
            SELECT
                client_ref,
                ROUND(SUM(CASE WHEN paid_date >= DATE '2025-12-01' THEN amount_ttc_eur ELSE 0 END) / 12.0, 2) AS avg_monthly_paid_12m,
                MAX(paid_date) AS last_payment_date,
                SUM(CASE WHEN paid_date >= DATE '2026-06-01' THEN 1 ELSE 0 END) AS payments_last_6m
            FROM node_invoice
            WHERE paid_date IS NOT NULL
              AND client_ref IS NOT NULL
            GROUP BY client_ref
        )
        SELECT
            o.client_ref,
            c.name AS client_name,
            c.branch,
            c.segment,
            c.phone,
            c.email,
            c.credit_limit_eur,
            o.overdue_invoice_count,
            o.overdue_ttc_eur,
            o.overdue_ht_eur,
            o.max_days_overdue,
            o.never_chased_count,
            COALESCE(p.avg_monthly_paid_12m, 0.0) AS avg_monthly_paid_12m,
            p.last_payment_date,
            COALESCE(p.payments_last_6m, 0) AS payments_last_6m,
            (c.credit_limit_eur IS NOT NULL AND o.overdue_ttc_eur > c.credit_limit_eur) AS credit_limit_breach,
            CASE
                WHEN COALESCE(p.payments_last_6m, 0) = 0 THEN 'GROUP_4_STOPPED_HUMAN_CALL'
                WHEN o.overdue_ttc_eur > (2.0 * COALESCE(p.avg_monthly_paid_12m, 0.0)) THEN 'GROUP_3_STRETCHED_EMI'
                WHEN o.overdue_ttc_eur <= 500.0 THEN 'GROUP_1_SMALL_AUTO_REMIND'
                ELSE 'GROUP_2_BIGGER_PERSONAL_CALL'
            END AS debtor_group,
            CASE
                WHEN COALESCE(p.payments_last_6m, 0) = 0 THEN 'HUMAN_CALL_ONLY_NO_AUTO_MSG'
                WHEN o.overdue_ttc_eur > (2.0 * COALESCE(p.avg_monthly_paid_12m, 0.0)) THEN 'OFFER_EMI_INSTALMENT_PLAN'
                WHEN o.overdue_ttc_eur <= 500.0 THEN 'AUTO_REMINDER_WITH_PAY_LINK'
                ELSE 'PERSONAL_EMAIL_OR_CALL'
            END AS recommended_action
        FROM overdue o
        LEFT JOIN node_client c ON o.client_ref = c.client_ref
        LEFT JOIN pay_hist p ON o.client_ref = p.client_ref
        """
    )

    # 5b. Data-Driven Top 36 Van Parts Kit (vs 2019 kit)
    con.execute(
        """
        CREATE OR REPLACE VIEW v_nisma_van_kit_top36 AS
        SELECT
            u.part_ref,
            p.label,
            p.family,
            p.brand,
            p.sell_ht_eur,
            COUNT(*) AS usage_count,
            SUM(u.qty_used) AS total_qty_used,
            p.stock_idf,
            p.stock_lyon
        FROM node_parts_used u
        LEFT JOIN node_part p ON u.part_ref = p.part_ref
        GROUP BY u.part_ref, p.label, p.family, p.brand, p.sell_ht_eur, p.stock_idf, p.stock_lyon
        ORDER BY usage_count DESC
        LIMIT 36
        """
    )

    # 5c. Dec 1-5 Waiting Jobs Whose Required Part Is Already In Warehouse Stock
    con.execute(
        """
        CREATE OR REPLACE VIEW v_nisma_waiting_jobs_in_stock AS
        SELECT
            o.operation_id,
            o.branch,
            o.client_ref,
            c.name AS client_name,
            o.priority,
            o.technician_ref,
            o.request_date AS planned_date,
            o.fault_code AS required_part_ref,
            p.label AS part_label,
            p.stock_idf,
            p.stock_lyon,
            CASE
                WHEN o.branch = 'Gennevilliers' THEN p.stock_idf > 0
                ELSE p.stock_lyon > 0
            END AS in_local_warehouse_stock
        FROM node_operation o
        LEFT JOIN node_client c ON o.client_ref = c.client_ref
        LEFT JOIN node_part p ON o.fault_code = p.part_ref
        WHERE o.result = 'planned'
          AND o.status = 'en_attente_piece'
          AND (
              (o.branch = 'Gennevilliers' AND COALESCE(p.stock_idf, 0) > 0)
              OR (o.branch = 'Vénissieux' AND COALESCE(p.stock_lyon, 0) > 0)
          )
        """
    )

    # 5d. F-Gas Legal Leak-Check Opportunities (> 5 t CO2 eq, no contract, > 12m since last check)
    con.execute(
        """
        CREATE OR REPLACE VIEW v_nisma_fgas_leak_opportunities AS
        WITH co2_calc AS (
            SELECT
                e.equipement_id,
                e.client_ref,
                c.name AS client_name,
                e.branch,
                e.equipment_type,
                e.brand,
                e.refrigerant,
                e.charge_kg,
                e.last_leak_check,
                e.contrat_id,
                ROUND(
                    e.charge_kg * CASE e.refrigerant
                        WHEN 'R404A' THEN 3922
                        WHEN 'R452A' THEN 2140
                        WHEN 'R134a' THEN 1430
                        WHEN 'R449A' THEN 1397
                        WHEN 'R290' THEN 3
                        WHEN 'R744' THEN 1
                        ELSE 0
                    END / 1000.0,
                    2
                ) AS tonnes_co2_eq
            FROM node_equipment e
            LEFT JOIN node_client c ON e.client_ref = c.client_ref
            WHERE e.charge_kg IS NOT NULL AND e.charge_kg > 0
        )
        SELECT *
        FROM co2_calc
        WHERE tonnes_co2_eq >= 5.0
          AND contrat_id IS NULL
          AND (last_leak_check IS NULL OR last_leak_check < DATE '2025-12-01')
        ORDER BY tonnes_co2_eq DESC
        """
    )

    # 5e. v1.1 EU Regulation 2024/573 exact leak-check due view
    con.execute(
        """
        CREATE OR REPLACE VIEW v_leak_check_due AS
        WITH calc AS (
            SELECT
                e.equipement_id,
                e.client_ref,
                cw.master_id,
                e.branch,
                e.equipment_type,
                e.brand,
                e.refrigerant,
                e.charge_kg,
                e.contrat_id,
                e.last_leak_check AS last_check,
                ROUND(
                    e.charge_kg * CASE e.refrigerant
                        WHEN 'R404A' THEN 3922
                        WHEN 'R452A' THEN 2140
                        WHEN 'R134a' THEN 1430
                        WHEN 'R449A' THEN 1397
                        WHEN 'R290' THEN 3
                        WHEN 'R744' THEN 1
                        ELSE 0
                    END / 1000.0,
                    2
                ) AS tonnes_co2_eq
            FROM node_equipment e
            LEFT JOIN client_crosswalk cw ON e.client_ref = cw.source_account_id
            WHERE e.charge_kg IS NOT NULL AND e.charge_kg > 0
        ),
        with_interval AS (
            SELECT
                *,
                CASE
                    WHEN tonnes_co2_eq >= 500.0 THEN 3
                    WHEN tonnes_co2_eq >= 50.0 THEN 6
                    WHEN tonnes_co2_eq >= 5.0 THEN 12
                    ELSE NULL
                END AS interval_months
            FROM calc
        )
        SELECT
            *,
            CASE
                WHEN last_check IS NOT NULL AND interval_months IS NOT NULL
                THEN (last_check + interval_months * INTERVAL '1 month')::DATE
                ELSE DATE '2026-01-01'
            END AS next_check_date
        FROM with_interval
        WHERE interval_months IS NOT NULL
        """
    )

    # 6. Parts-to-take statistics for the technician job brief (complaint + machine + brand -> part)
    kit_doc = s_dir.parent.parent / "raw" / "context-en" / "documents" / "kit_vehicule_2019.md"
    build_parts_brief_tables(con, kit_doc if kit_doc.exists() else None)

    counts: dict[str, int] = {}
    for tbl in [
        "ontology_definitions",
        "node_client",
        "client_crosswalk",
        "node_client_master",
        "node_employee",
        "node_equipment",
        "node_contract",
        "node_operation",
        "operation_equipment_link",
        "node_quote",
        "quote_invoice_link",
        "node_invoice",
        "node_interaction",
        "node_message",
        "node_part",
        "node_warranty",
        "graph_edge",
        "part_stat_family",
        "part_stat_variant",
    ]:
        counts[tbl] = int(con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])

    con.close()
    return {"db_path": str(target_db), "counts": counts}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Brévane DuckDB Graph Ontology from Silver Parquet + YAML")
    parser.add_argument("--silver-dir", default=None)
    parser.add_argument("--ontology-dir", default=None)
    args = parser.parse_args()
    res = build_ontology_database(
        silver_dir=Path(args.silver_dir) if args.silver_dir else None,
        ontology_dir=Path(args.ontology_dir) if args.ontology_dir else None,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
