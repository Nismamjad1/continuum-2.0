"""Step 3: write the linked company tables. Read-only on data/.
Run from the project folder, after build_tables.py:  python work/build_company_data.py <output folder>
fuse_crm.py (step 2) runs automatically when it is imported here."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fuse_crm import c
O = sys.argv[1].rstrip('/') + '/'; os.makedirs(O, exist_ok=True); R = 'data/'
def t(n, p): c.execute(f"create table {n} as select * from read_csv('{R}{p}',header=true,all_varchar=true)")
for n, p in [('pl','interventions/interventions_planifiees.csv'),('pu','interventions/pieces_utilisees.csv'),('cat','stock/catalogue_pieces.csv'),('sm','stock/stock_magasins.csv'),
             ('ga','stock/garanties_constructeur.csv'),('rh','rh/salaries.csv'),('ac','telephonie/appels_aircall.csv')]: t(n, p)
c.execute("create table fg as select * from read_csv('work/tables/fgas.csv')")
c.execute("create table em as select * from read_json_auto('data/messagerie/courriels.jsonl')")
c.execute("create table tm as select * from read_json_auto('data/messagerie/teams.jsonl')")
def out(name, sql):
    c.execute(f"create table o_{name} as {sql}"); c.execute(f"copy o_{name} to '{O}{name}.csv' (header)")

out('clients', """select master client_id,nom name,enseigne chain,segment,adresse address,cp postal_code,ville city,agence branch,siret,contact,tel phone,email,
  case email_source when 'CRM' then 'from CRM' when 'mailbox, to confirm' then 'rebuilt from mailbox, to confirm' end email_origin,commercial sales_rep,client_depuis client_since,actif active,encours_autorise credit_limit_eur,
  nb_comptes old_accounts,anciens_codes old_codes,machines,contrat_actif active_contract,contrat_echu_le contract_expired_on,pannes_12m breakdowns_12m,derniere_visite last_visit,devis_ouverts open_quotes,impaye_echu_ttc overdue_eur_incl_vat from memo order by 1""")
out('client_accounts', """select xw.code old_code,source old_system,master client_id,case (select any_value(rule) from pairs where a=xw.code or b=xw.code) when 'SIRET' then 'same SIRET' when 'phone + address' then 'same phone and address' else 'single account' end merge_rule
  from xw join acc using(code) order by 3,1""")
out('machines', """select eq.equipement_id machine_id,xw.master client_id,eq.client_ref old_client_code,eq.type,marque brand,modele model,numero_serie serial_number,localisation place,try_cast(date_mise_en_service as date) in_service_since,vendu_par_brevane='oui' sold_by_brevane,
  eq.contrat_id contract_id,eq.fluide gas,fg.kg gas_kg,tco2e gas_t_co2_eq,last_check last_leak_check,case when tco2e>=500 then 3 when tco2e>=50 then 6 when tco2e>=5 then 12 end leak_check_every_months,
  (last_check+to_months(case when tco2e>=500 then 3 when tco2e>=50 then 6 when tco2e>=5 then 12 end))::date next_leak_check_due
  from eq join xw on xw.code=eq.client_ref left join fg on fg.equip=eq.equipement_id order by 1""")
out('contracts', """select contrat_id contract_id,master client_id,client_ref old_client_code,formule plan,dd start_date,df end_date,reconduction renewal,px yearly_price_eur_excl_vat,try_cast(nb_equipements as int) machines_covered,statut status from ctr order by 1""")
out('quotes', """select devis_id quote_id,xw.master client_id,client_ref old_client_code,agence branch,try_cast(date_demande as date) asked_on,try_cast(date_envoi as date) sent_on,try_cast(date_reponse as date) answered_on,origine origin,objet subject,
  try_cast(montant_ht as double) amount_eur_excl_vat,statut status,intervention_liee from_job_id,
  case when statut<>'accepte' then null when objet ilike 'Contrat%' then 'contract' when devis_id in(select devis_id from ql) then 'found' else 'not found yet' end invoice_link from dv join xw on xw.code=client_ref order by 1""")
out('quote_invoice_links', """select devis_id quote_id,numero invoice_id,master client_id,case when abs(inv_ht-ht)<1 then 'same client + full amount' when nature='acompte' then 'same client + 30% deposit' else 'same client + 70% balance' end found_by,ht quote_eur_excl_vat,inv_ht invoice_eur_excl_vat,d invoice_date from ql order by 1,7,2""")
# chargeable work: breakdowns, returns and leak checks without a contract, breakdowns on an Essentiel plan (travel included), and absent clients without a contract
c.execute("""create table vb as select *,(statut='terminee' and ((formule is null and type in('DEP','RET','CTRL')) or (formule='Essentiel' and type='DEP'))) or (statut='client_absent' and formule is null) chargeable,
  case when statut='client_absent' then case agence when 'IDF' then 79 else 69 end when type='CTRL' then case agence when 'IDF' then 145 else 135 end when type='DEP' and formule is null then est_value
   else (case agence when 'IDF' then 92 else 86 end)*greatest(1,ceil(site_min/30)/2)+parts_value end price from visits""")
out('jobs', """select v.id job_id,case v.agence when 'IDF' then 'Paris' else 'Lyon' end branch,xw.master client_id,v.client old_client_code,coalesce(v.equip,ml.equipement_id) machine_id,
  case when v.equip is not null then 'number on the job' when ml.equipement_id is not null then 'client + type + place' when v.materiel is not null then 'not linked, ask' end machine_link,
  case v.type when 'DEP' then 'breakdown' when 'RET' then 'return visit' when 'PREV' then 'preventive' when 'CTRL' then 'leak check' when 'INSTAL' then 'installation' else 'quote visit' end job_type,
  v.prio priority,v.demande_ts asked_at,case when v.agence='IDF' then v.visite_ts::varchar else v.visite_ts::date::varchar end visited_at,v.tech technician,v.site_min minutes_on_site,
  case v.statut when 'terminee' then 'done' when 'client_absent' then 'client absent' else 'cancelled' end status,case v.resultat when 'resolu' then 'fixed' when 'piece_a_commander' then 'part to order' when 'non_resolu' then 'not fixed' when 'devis_a_faire' then 'quote needed' end result,
  case v.rapport when 'papier' then 'paper' else v.rapport end report,case when v.origin_id not like 'D%' then v.origin_id end first_job_id,case when v.origin_id is null or v.origin_id like 'D%' then null when v.origin_assumed then 'assumed: same client, last unfixed breakdown within 90 days' else 'given by the app' end first_job_link,case when v.origin_id like 'D%' then v.origin_id end from_quote_id,
  v.contrat_at_visit contract_id,v.parts_value parts_eur_excl_vat,v.est_value estimated_price_eur_excl_vat,v.invoice_ht invoiced_eur_excl_vat,
  case when billed then 'invoiced' when v.type='INSTAL' and not chargeable then 'billed through its quote' when not chargeable then 'not charged per job' when v.statut='terminee' and billed_or_maybe then 'maybe invoiced, invoice has no job number'
   when v.visite_ts<date '2026-10-20' then 'no invoice found, older than 6 weeks' else 'no invoice yet, last 6 weeks' end billing_status,
  case when chargeable and not billed and not (v.statut='terminee' and billed_or_maybe) then round(price,2) end missing_invoice_eur_excl_vat
  from vb v join xw on xw.code=v.client left join (select * from ml where n=1) ml on ml.bon=v.id order by 1""")
out('planned_jobs', """select planif_id planned_id,try_cast(date_prevue as date) planned_on,creneau_prevu time_slot,agence branch,xw.master client_id,equipement_id machine_id,pl.type job_type,priorite priority,technicien technician,statut status,piece_attendue part_awaited,intervention_origine first_job_id from pl join xw on xw.code=client_ref order by 1""")
out('invoices', """select i.numero invoice_id,case i.agence when 'IDF' then 'Paris' else 'Lyon' end branch,i.master client_id,i.client old_client_code,
  case when i.client is not null then 'code on the invoice' when exists(select 1 from visits v where v.id=i.ref) then 'found by its job' when exists(select 1 from ct where ct.contrat_id=i.contrat_id) then 'found by its contract' else 'found by exact name' end client_link,
  i.nature kind,i.ref job_id,i.contrat_id contract_id,i.d invoice_date,i.due due_date,i.paid paid_on,i.ht eur_excl_vat,i.ttc eur_incl_vat,i.relances reminders,(i.paid is null and i.due<date '2026-12-01') overdue from inv i order by 1""")
out('parts_used', """select pu.intervention_id job_id,v.client_id,v.machine_id,ref_piece part_id,try_cast(quantite as double) quantity,origine taken_from from pu left join o_jobs v on v.job_id=pu.intervention_id order by 1,4""")
out('parts', """select cat.ref part_id,libelle label,famille family,marque brand,try_cast(prix_achat_ht as double) buy_eur,try_cast(prix_vente_ht as double) sell_eur,try_cast(stock_gennevilliers as int) stock_paris,try_cast(stock_venissieux as int) stock_lyon,try_cast(seuil_reappro as int) reorder_level from cat left join sm using(ref) order by 1""")
out('warranty_claims', """select demande_id claim_id,intervention_id job_id,v.client_id,ga.equipement_id machine_id,fabricant manufacturer,ref_piece part_id,try_cast(date_demande as date) claimed_on,try_cast(montant_reclame_ht as double) claimed_eur,ga.statut status,try_cast(avoir_ht as double) credited_eur from ga left join o_jobs v on v.job_id=ga.intervention_id order by 1""")
out('calls', """select strftime(date_heure::timestamp,'%Y-%m-%d %H:%M:%S') called_at,file line,xw.master client_id,client_ref old_client_code,try_cast(attente_s as int) wait_seconds,decroche='oui' answered,try_cast(duree_s as int) duration_seconds,motif reason from ac left join xw on xw.code=client_ref order by 1""")

# messages -> jobs. Kept only when exactly one job fits. Message texts are not copied.
c.execute("""create table rq as select *,boite like 'sav-lyon%' lyon from em where boite like 'sav%' and a=boite and id=thread and de not ilike '%brevane%' and (objet ilike '%panne%' or objet ilike '%intervention' or objet ilike '%dépannage%') and objet not ilike '%relance%'""")
c.execute("""create table who as select distinct lower(email) e,code client,false lyon from acc where source='Sellsy' and email is not null
  union all select lymail.e,code,true from lymail join xw using(master)""")
c.execute("""create table mj as
  select rq.id,'email' channel,rq.date sent_at,v.id job_id,case when rq.lyon then 'email domain = client name, within 48 h' else 'sender address, within 48 h' end found_by from rq join who on who.e=lower(rq.de) and who.lyon=rq.lyon join visits v on v.client=who.client and v.type='DEP' and abs(date_diff('hour',v.demande_ts,rq.date))<=48
  union all
  select g.id,'teams',g.date,v.id,'technician + day + part number' from tm g join rh on rh.matricule=g.auteur join visits v on v.tech in(g.auteur,rh.initiales) and v.visite_ts::date=g.date::date and v.statut='terminee'
   and v.compte_rendu ilike '%'||regexp_extract(g.texte,'[A-Z]+-[A-Z]+-[0-9]+')||'%' where g.canal='#magasin' and coalesce(g.reponse_a,'')=''""")
out('message_job_links', """select id message_id,any_value(channel) channel,any_value(sent_at) sent_at,min(mj.job_id) job_id,any_value(j.client_id) client_id,any_value(found_by) found_by from mj join o_jobs j using(job_id) group by 1 having count(distinct mj.job_id)=1 order by 1""")
