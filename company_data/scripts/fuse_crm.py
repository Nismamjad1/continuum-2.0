"""Fuse Sellsy (Paris) + EBP (Lyon) clients into one list. Read-only on data/. Writes outputs/crm/.
Run from the project folder: .venv/bin/python work/fuse_crm.py"""
import duckdb, unicodedata, re
c = duckdb.connect(); R = 'data/'; O = 'outputs/crm/'
def t(n, p, s=','): c.execute(f"create table {n} as select * from read_csv('{R}{p}',delim='{s}',header=true,all_varchar=true)")
for n, p, s in [('ci','crm/clients_idf_sellsy.csv',','),('cl','crm/clients_lyon_ebp.csv',';'),('ct','contrats/contrats_maintenance.csv',','),
                ('vl','interventions/interventions_lyon.csv',';'),('eq','parc/parc_equipements.csv',','),('dv','commerce/devis.csv',',')]: t(n, p, s)
for n in ['visits', 'invoices']: c.execute(f"create table {n} as select * from read_csv('work/tables/{n}.csv')")
def na(x):
    if x is None: return None
    x = unicodedata.normalize('NFKD', x).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', ' ', x).strip()
c.create_function('na', na, ['VARCHAR'], 'VARCHAR', null_handling='special')

# 1. one shape for both files
c.execute(r"""create table acc as
 select id_client code,'Sellsy' source,raison_sociale nom,enseigne_groupe enseigne,segment,adresse,code_postal cp,ville,regexp_replace(coalesce(siret,''),'[^0-9]','','g') siret,
   contact_principal contact,regexp_replace(coalesce(telephone,''),'[^0-9]','','g') tel,lower(email) email,commercial_id rep,try_cast(date_creation as date) cree,statut='actif' actif,null::double encours
 from ci union all
 select "Code",'EBP',"Nom",null,case na("Catégorie") when 'restaurant' then 'Restaurant indépendant' when 'cafe bar brasserie' then 'Café-bar-brasserie' when 'boulangerie patisserie' then 'Boulangerie-pâtisserie'
   when 'superette' then 'Supérette / commerce alimentaire' when 'hotel' then 'Hôtel' when 'traiteur' then 'Traiteur / laboratoire' end,
   "Adresse 1","CP","Ville",regexp_replace(coalesce("Siret",''),'[^0-9]','','g'),null,regexp_replace(coalesce("Tél",''),'[^0-9]','','g'),null,"Représentant",
   (case when length("Date création")=8 then try_strptime("Date création",'%d/%m/%y') else try_strptime("Date création",'%d/%m/%Y') end)::date,"Actif"='Oui',
   try_cast(replace(replace(replace("Encours autorisé",' ',''),chr(160),''),',','.') as double) from cl""")

# 2. match: same SIRET, or same phone AND same address with no contradicting SIRET. Phone alone is never enough.
c.execute("""create table pairs as select a.code a,b.code b,case when a.siret<>'' and a.siret=b.siret then 'SIRET' else 'phone + address' end rule
 from acc a join acc b on a.code<b.code and ((a.siret<>'' and a.siret=b.siret)
   or (a.tel<>'' and a.tel=b.tel and na(a.adresse)=na(b.adresse) and a.cp=b.cp and (a.siret='' or b.siret='' or a.siret=b.siret)))""")
par = {r[0]: r[0] for r in c.execute("select code from acc").fetchall()}
def f(x):
    while par[x] != x: x = par[x]
    return x
for a, b in c.execute("select a,b from pairs order by 1,2").fetchall(): par[max(f(a), f(b))] = min(f(a), f(b))
c.execute("create table grp(code varchar, g varchar)"); c.executemany("insert into grp values(?,?)", [(k, f(k)) for k in par])
c.execute("""create table xw as select grp.code, 'BRV-'||lpad(dense_rank() over(order by g)::varchar,5,'0') master from grp""")

# 3. which account is the main one: the account with the oldest real activity is not reliable, so use number of jobs, then machines
c.execute("""create table act as select acc.code,(select count(*) from visits v where v.client=acc.code) jobs,(select count(*) from eq where client_ref=acc.code) machines from acc""")
c.execute("""create table r as select acc.*,xw.master,act.jobs,act.machines,
  row_number() over(partition by master order by (nom ilike '%ancien compte%'), act.machines desc, act.jobs desc, code) rk from acc join xw using(code) join act using(code)""")
def best(col, cond): return f"arg_min({col}, rk) filter(where {cond})"
c.execute(f"""create table fused as select master,
  coalesce({best('nom',"nom not ilike '%ancien compte%' and nom<>upper(nom)")},{best('nom',"nom not ilike '%ancien compte%'")},arg_min(nom,rk)) nom,
  {best('enseigne','enseigne is not null')} enseigne, {best('segment','segment is not null')} segment, arg_min(adresse,rk) adresse, arg_min(cp,rk) cp, arg_min(ville,rk) ville,
  case when arg_min(cp,rk) like '69%' then 'Lyon' else 'Paris' end agence, max(nullif(siret,'')) siret, {best('contact','contact is not null')} contact,
  arg_min(tel,rk) tel, {best('email','email is not null')} email, arg_min(rep,rk) commercial, min(cree) client_depuis, bool_or(actif) actif, max(encours) encours_autorise,
  count(*) nb_comptes, string_agg(code,' + ' order by rk) anciens_codes from r group by master""")

# 3b. Paris invoices with no client code: take the client from the job, then the contract, then an exact unique name
c.execute("create table fi as select * from read_csv('data/finance/factures_idf_sage.csv',all_varchar=true)")
c.execute("""create table inv as select i.*,coalesce(x.master,(select min(z.master) from visits v join xw z on z.code=v.client where v.id=i.ref),
   (select z.master from ct join xw z on z.code=ct.client_ref where ct.contrat_id=i.contrat_id),
   (select case when count(distinct z.master)=1 then min(z.master) end from fi join acc a on na(a.nom)=na(fi.client_libelle) join xw z on z.code=a.code where fi.numero=i.numero)) master
 from invoices i left join xw x on x.code=i.client""")

# 3c. Lyon emails: the sender's domain is the client's name. Kept only if it fits exactly one Lyon client. Marked as "to confirm".
c.execute("create macro dom(x) as regexp_replace(split_part(split_part(lower(x),'@',2),'.',1),'[^a-z0-9]','','g')")
c.execute("""create table lymail as with s as (select distinct lower(de) e from read_json_auto('data/messagerie/courriels.jsonl') where boite like 'sav-lyon%' and de not ilike '%brevane%'),
  k as (select e,count(distinct master) n,min(master) master from s join fused f on f.agence='Lyon' and starts_with(replace(na(f.nom),' ',''),dom(e)) group by 1)
  select master,min(e) e from k where n=1 group by 1""")
c.execute("alter table fused add column email_source varchar")
c.execute("update fused set email_source='CRM' where email is not null")
c.execute("update fused set email=lymail.e,email_source='mailbox, to confirm' from lymail where lymail.master=fused.master and fused.email is null")

# 3d. won quotes -> invoices: no shared number exists, so use client + amount (full, 30% deposit or 70% balance)
c.execute("""create table won as select devis_id,xw.master,objet,try_cast(montant_ht as double) ht,try_cast(date_reponse as date) dr from dv join xw on xw.code=client_ref where statut='accepte'""")
c.execute("""create table ql as select w.*,i.numero,i.nature,i.d,i.ht inv_ht from won w join inv i on i.master=w.master and i.nature in('installation','vente_materiel','reparation','acompte') and i.d between w.dr-3 and w.dr+200
   and (abs(i.ht-w.ht)<1 or (i.nature='acompte' and abs(i.ht-0.3*w.ht)<2) or (i.nature='installation' and abs(i.ht-0.7*w.ht)<2))""")

# 4. company memory per client, at 30 Nov 2026
c.execute("""create table ctr as select xw.master,ct.*,try_cast(date_debut as date) dd,try_cast(date_fin as date) df,try_cast(prix_annuel_ht as double) px from ct join xw on xw.code=ct.client_ref""")
c.execute("""create table memo as select f.*,
 (select count(*) from eq join xw on xw.code=client_ref where xw.master=f.master) machines,
 (select string_agg(formule,' + ') from ctr where ctr.master=f.master and statut='actif') contrat_actif,
 (select max(df) from ctr where ctr.master=f.master and statut like 'échu%') contrat_echu_le,
 (select count(*) from visits v join xw on xw.code=v.client where xw.master=f.master and type='DEP' and statut='terminee' and visite_ts>=date '2025-12-01') pannes_12m,
 (select max(visite_ts)::date from visits v join xw on xw.code=v.client where xw.master=f.master and statut='terminee') derniere_visite,
 (select count(*) from dv join xw on xw.code=client_ref where xw.master=f.master and statut in('a_envoyer','en_attente')) devis_ouverts,
 (select round(coalesce(sum(ttc),0),2) from inv i where i.master=f.master and paid is null and due<date '2026-12-01') impaye_echu_ttc
 from fused f""")

# 5. Lyon free-text machines -> machine number (same client + same type + same place)
W = {'Machine à glaçons':['la machine a glace','la machine a glacons'],'Vitrine réfrigérée':['la vitrine','la vitrine refrigeree','la vitrine patisserie'],'Armoire réfrigérée':['le frigo','l armoire froide','l armoire positive'],
 'Groupe de condensation':['le groupe froid','le groupe sur le toit'],'Four mixte':['le four','le four mixte'],'Lave-vaisselle à capot':['le lave vaisselle','la plonge','le lave vaisselle a capot'],
 'Chambre froide négative':['le congelateur chambre','la chambre froide negative','la cf neg','la chambre froide'],'Chambre froide positive':['la cf positive','la chambre froide'],'Cellule de refroidissement':['la cellule','la cellule de refroidissement'],
 'Saladette / table réfrigérée':['la table froide','le tour refrigere','la saladette'],'Fourneau / plaque':['le piano','les feux'],"Hotte d'extraction":['l extraction','la hotte']}
c.execute("create table w(type varchar, mot varchar)"); c.executemany("insert into w values(?,?)", [(k, x) for k, v in W.items() for x in v])
P = 'salle|reserve|laboratoire|toit groupe|sous sol|cuisine|cour|cave|comptoir|arriere boutique'
c.execute(f"""create table ft as select "N° bon" bon,xw.master,"Matériel" texte,trim(regexp_replace(na("Matériel"),'({P})$','')) mot,regexp_extract(na("Matériel"),'({P})$',1) lieu from vl join xw on xw.code="Code client" where "Matériel" not like 'EQ-%'""")
c.execute("""create table e2 as select equipement_id,type,na(localisation) lieu,master from eq join xw on xw.code=client_ref""")
c.execute("""create table ml as select ft.bon,ft.master,ft.texte,count(distinct e2.equipement_id) n,min(e2.equipement_id) equipement_id,
  (select count(*) from e2 z join w on w.type=z.type and w.mot=ft.mot where z.master=ft.master) same_type from ft left join w on w.mot=ft.mot left join e2 on e2.master=ft.master and e2.type=w.type and e2.lieu=ft.lieu group by all""")

c.execute(f"copy (select * from memo order by master) to '{O}clients_fused.csv' (header)")
c.execute(f"copy (select code ancien_code,source,master,(select any_value(rule) from pairs where a=xw.code or b=xw.code) regle from xw join acc using(code) order by master,code) to '{O}client_crosswalk.csv' (header)")
c.execute(f"copy (select bon,master,texte,equipement_id from ml where n=1 order by bon) to '{O}lyon_machine_links.csv' (header)")
c.execute(f"copy (select devis_id,master,objet,ht montant_devis,numero facture,nature,inv_ht montant_facture,d date_facture from ql order by devis_id,d) to '{O}quote_invoice_links.csv' (header)")
if __name__ == '__main__':
    q = lambda x: c.execute(x).fetchall()
    print('accounts, clients', q("select (select count(*) from acc),(select count(*) from fused)"))
    print('pairs by rule', q("select rule,count(*) from pairs group by 1"), 'cross-site', q("select x.source||'+'||y.source,count(*) from pairs join acc x on x.code=a join acc y on y.code=b group by 1"))
    print('biggest group', q("select max(nb_comptes) from fused"))
    print('Lyon free text: total, one machine, several, none with type there, type absent', q("select count(*),count(*) filter(where n=1),count(*) filter(where n>1),count(*) filter(where n=0 and same_type>0),count(*) filter(where same_type=0) from ml"))
    print('invoices without a client', q("select count(*) from inv where master is null"), 'unpaid: raw, in memory', q("select (select round(sum(ttc),2) from invoices where paid is null and due<date '2026-12-01'),(select round(sum(impaye_echu_ttc),2) from memo)"))
    print('Lyon emails', q("select email_source,count(*) from fused where agence='Lyon' group by 1"))
    print('won quotes (not contracts) linked to an invoice', q("select count(*),count(*) filter(where devis_id in(select devis_id from ql)) from won where objet not ilike 'Contrat%'"))
