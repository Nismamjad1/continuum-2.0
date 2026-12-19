"""Phase 1: one clean copy of Paris + Lyon in work/tables/ (read-only on data/). Run: .venv/bin/python work/build_tables.py"""
import duckdb
R = 'data/'; O = 'work/tables/'
c = duckdb.connect()
def t(n, p, sep=','): c.execute(f"create table {n} as select * from read_csv('{R}{p}',delim='{sep}',header=true,all_varchar=true)")
for n, p, s in [('idf0','interventions/interventions_idf.csv',','),('ly0','interventions/interventions_lyon.csv',';'),('pu','interventions/pieces_utilisees.csv',','),
                ('ct','contrats/contrats_maintenance.csv',','),('fi','finance/factures_idf_sage.csv',','),('fl','finance/factures_lyon_ebp.csv',';'),
                ('parc','parc/parc_equipements.csv',','),('cat','stock/catalogue_pieces.csv',','),('g','stock/garanties_constructeur.csv',','),
                ('ci','crm/clients_idf_sellsy.csv',','),('cl','crm/clients_lyon_ebp.csv',';')]: t(n, p, s)
c.execute(r"""
create macro fd(x) as (case when length(trim(x))=8 then try_strptime(trim(x),'%d/%m/%y') else try_strptime(trim(x),'%d/%m/%Y') end)::date;
create macro fts(x) as coalesce(try_strptime(trim(x),'%d/%m/%Y %H:%M'),try_strptime(trim(x),'%d/%m/%y %H:%M'));
create macro fn(x) as try_cast(replace(replace(replace(x,' ',''),chr(160),''),',','.') as double);
create macro dmin(x) as case when x like '%h%' then try_cast(split_part(x,'h',1) as int)*60+coalesce(try_cast(split_part(x,'h',2) as int),0) else try_cast(replace(x,',','.') as double) end;

create table inv as
 select numero, 'IDF' agence, client_ref client, try_cast(date_facture as date) d, nature, intervention_id ref, contrat_id, try_cast(montant_ht as double) ht, try_cast(montant_ttc as double) ttc,
        try_cast(date_echeance as date) due, try_cast(date_reglement as date) paid, coalesce(try_cast(nb_relances as int),0) relances from fi
 union all select "N° pièce",'LYON',"Code client",fd("Date"),lower("Nature"),"Réf. bon",null,fn("Total HT"),fn("Total TTC"),fd("Echéance"),fd("Réglée le"),coalesce(try_cast("Relances" as int),0) from fl;

create table v0 as
 select distinct on (intervention_id) intervention_id id,'IDF' agence,client_ref client,equipement_id equip,null materiel,
  case type when 'depannage' then 'DEP' when 'revisite' then 'RET' when 'preventive' then 'PREV' when 'controle_etancheite' then 'CTRL' when 'installation' then 'INSTAL' else 'VISITE' end type,
  priorite prio, try_cast(date_demande as timestamp) demande_ts, try_cast(debut_intervention as timestamp) visite_ts, technicien tech,
  try_cast(trajet_min as double) trajet_min, try_cast(duree_sur_site_min as double) site_min, statut, resultat, symptome_client symptome, compte_rendu, rapport,
  intervention_origine origin_id, null::date saisi_le from idf0
 union all
 select "N° bon",'LYON',"Code client",case when "Matériel" like 'EQ-%' then "Matériel" end,"Matériel",
  case "Type" when 'RETOUR' then 'RET' when 'CTRL FLUIDE' then 'CTRL' else "Type" end,"Prio",fts("Date demande"),
  greatest(fd("Date interv")::timestamp + interval 12 hour, fts("Date demande") + interval 1 hour),"Tech",null,dmin("Durée"),
  case "Etat" when 'TERMINEE' then 'terminee' when 'CLIENT ABSENT' then 'client_absent' else 'annulee' end,replace("Résultat",' ','_'),"Panne signalée","Observations",'papier',null,fd("Saisi le") from ly0;

-- Lyon return visits carry no link: ASSUMED link = latest unresolved breakdown of the same client in the 90 days before (same machine preferred)
create table lylink as select rid, oid from (
  select r.id rid, o.id oid, row_number() over (partition by r.id order by (o.materiel is not distinct from r.materiel) desc, o.visite_ts desc) k
  from v0 r join v0 o on o.agence='LYON' and o.client=r.client and o.type='DEP' and o.resultat in ('piece_a_commander','non_resolu')
       and o.visite_ts<=r.visite_ts and o.visite_ts>=r.visite_ts - interval 90 day
  where r.agence='LYON' and r.type='RET') where k=1;

create table contr as select *, try_cast(date_debut as date) dd, try_cast(date_fin as date) df from ct;
create table parts as select intervention_id id, sum(try_cast(quantite as double)*try_cast(cat.prix_vente_ht as double)) pv from pu left join cat on cat.ref=pu.ref_piece group by 1;
create table invref as select ref, sum(ht) ht, min(d) d, max(paid) paid, count(*) n, bool_and(paid is not null) all_paid from inv where ref is not null group by 1;

create table visits as
 select v0.* replace (coalesce(v0.origin_id, l.oid) as origin_id), (l.oid is not null) origin_assumed,
  k.formule, k.contrat_id contrat_at_visit, coalesce(p.pv,0) parts_value,
  round((case v0.agence when 'IDF' then 79+92*greatest(1,ceil(site_min/30)/2) else 69+86*greatest(1,ceil(site_min/30)/2) end)+coalesce(p.pv,0),2) est_value,
  (i.ref is not null) billed, i.ht invoice_ht, i.d invoice_date, case when i.all_paid then i.paid end paid_date,
  (i.ref is not null or exists(select 1 from inv u where u.ref is null and u.nature='intervention' and u.client=v0.client and u.d between v0.visite_ts::date and v0.visite_ts::date+60)) billed_or_maybe
 from v0 left join lylink l on l.rid=v0.id
 left join contr k on k.client_ref=v0.client and v0.visite_ts::date>=k.dd and (k.df is null or v0.visite_ts::date<=k.df)
 left join parts p on p.id=v0.id left join invref i on i.ref=v0.id;
""")
print(c.execute("select count(*),count(distinct id) from visits").fetchone(), 'visits (rows, distinct)')
print(c.execute("select count(*) filter(where origin_assumed), count(*) from visits where agence='LYON' and type='RET'").fetchone(), 'Lyon returns linked by assumption / all')

# event log: one case = one completed out-of-contract breakdown
c.execute("""
create table cases as select *, case when agence='LYON' then 'LYON papier' when rapport='app' then 'IDF app' else 'IDF papier' end flux
  from visits where type='DEP' and statut='terminee' and formule is null;
create table events as
  select id case_id, flux, 'Demande client' activity, demande_ts ts, null resource from cases
  union all select id, flux, 'Première visite', visite_ts, tech from cases
  union all select c.id, c.flux, 'Revisite', r.visite_ts, r.tech from cases c join visits r on r.origin_id=c.id and r.type='RET' and r.statut='terminee'
  union all select id, flux, 'Saisie du bon papier', saisi_le::timestamp + interval 13 hour, 'Assistante exploitation' from cases where agence='LYON' and saisi_le is not null
  union all select id, flux, 'Facture', invoice_date::timestamp + interval 14 hour, 'Facturation' from cases where billed
  union all select id, flux, 'Paiement', paid_date::timestamp + interval 15 hour, 'Client' from cases where paid_date is not null;
""")

# warranty: branded part fitted inside the maker's warranty window (memo garanties_fabricants.md)
c.execute("""
create table warranty as select pu.intervention_id id, v.agence, v.visite_ts::date d, pu.ref_piece ref, p.marque, p.equipement_id equip, p.vendu_par_brevane,
  try_cast(p.date_mise_en_service as date) mise_en_service,
  round(try_cast(cat.prix_achat_ht as double)*try_cast(pu.quantite as double)+65,2) eur,
  (g.intervention_id is not null) claimed, g.statut claim_statut, (v.visite_ts::date >= date '2026-12-01' - 60) still_claimable
 from pu join visits v on v.id=pu.intervention_id join parc p on p.equipement_id=v.equip join cat on cat.ref=pu.ref_piece left join g on g.intervention_id=pu.intervention_id
 where split_part(pu.ref_piece,'-',1) not in ('FLUID','FILTR','JOINT','SONDE','CONTA','CONDO') and pu.ref_piece not like 'THERM-UNI%' and cat.marque=p.marque
   and v.visite_ts::date >= try_cast(p.date_mise_en_service as date)
   and v.visite_ts::date <= try_cast(p.date_mise_en_service as date) + to_months(case when p.marque in ('Polarys','Glacéo','Vulcane') then 24 else 12 end);

-- F-gas: tonnes CO2e = kg x GWP / 1000 (memo_fluides_frigorigenes_2026.md)
create table fgas as select equipement_id equip, client_ref client, agence, type, fluide, fn(charge_kg) kg,
  round(fn(charge_kg)*case fluide when 'R404A' then 3922 when 'R134a' then 1430 when 'R452A' then 2140 when 'R449A' then 1397 when 'R290' then 3 when 'R744' then 1 end/1000,2) tco2e,
  (contrat_id is not null and contrat_id in (select contrat_id from contr where statut='actif')) under_contract,
  try_cast(dernier_controle_etancheite as date) last_check, case agence when 'Gennevilliers' then 145 else 135 end fee
 from parc;

-- preventive visits promised (1 Essentiel, 2 Confort/Premium) vs done, Dec 2025 - Nov 2026, contracts active the whole year
create table preventive as select k.contrat_id, k.client_ref client, k.formule, try_cast(k.prix_annuel_ht as double) prix, case k.formule when 'Essentiel' then 1 else 2 end promised,
  (select count(*) from visits v where v.client=k.client_ref and v.type='PREV' and v.statut='terminee' and v.visite_ts>='2025-12-01') done,
  case when k.client_ref like '411LY%' then 'LYON' else 'IDF' end agence
 from contr k where k.statut='actif' and k.dd<='2025-12-01';

create table clients as select id_client client,'IDF' agence,raison_sociale nom,enseigne_groupe enseigne,segment,replace(siret,' ','') siret,code_postal cp from ci
  union all select "Code",'LYON',"Nom",null,"Catégorie",replace("Siret",' ',''),"CP" from cl;
""")
for n in ['visits','inv','events','warranty','fgas','preventive','clients']:
    out = 'invoices' if n == 'inv' else n
    c.execute(f"copy {n} to '{O}{out}.csv' (header)"); print(out, c.execute(f'select count(*) from {n}').fetchone()[0])
print(c.execute("select flux,count(*),count(*) filter(where billed),count(*) filter(where paid_date is not null) from cases group by 1 order by 1").fetchall())
print('contract id on Paris visit but no contract in force that day:', c.execute("select count(*), count(*) filter(where not billed), round(sum(est_value) filter(where not billed)) from visits v join idf0 r on r.intervention_id=v.id where v.agence='IDF' and v.type='DEP' and v.statut='terminee' and r.contrat_id is not null and v.formule is null").fetchall())
