# PoC Azure — Migrazione a TLS 1.3 ed Eliminazione Static RSA

Status: needs-info

## Problem Statement

La leadership di sicurezza ha richiesto una revisione di tutti gli entry point Azure con terminazione TLS perché le cipher suite **Static RSA su TLS 1.2 (`TLS_RSA_WITH_*`)** non garantiscono *Perfect Forward Secrecy* (PFS) ed espongono il canale a debolezze note dello scambio chiavi RSA statico. L'organizzazione intende migrare verso **TLS 1.3**, ma esistono ancora client attivi che dipendono da **TLS 1.2**.

Il team di ingegneria deve quindi fornire evidenze riproducibili su infrastruttura reale che dimostrino:
1. dove **TLS 1.3 e TLS 1.2 hardened** (privo di Static RSA e CBC) possono coesistere in sicurezza;
2. dove è possibile forzare **TLS 1.3-only** e con quale impatto sui client TLS 1.2;
3. dove e perché i **limiti della piattaforma Azure** o del **provider Terraform `azurerm` 4.x** impediscono il controllo diretto di versioni TLS o cipher suite.

## Solution

Progettare e realizzare una Proof of Concept (PoC) Azure autonoma, portabile e interamente dichiarata con **risorse ufficiali del provider Terraform `azurerm` 4.x** (senza alcun modulo Terraform), pubblicata sotto il sottodominio delegato `azure-sandbox.cloudstrategy.pagopa.it`.

L'architettura macro è organizzata in **tre lane di traffico indipendenti**:

```mermaid
flowchart TB
    Client["Client / Suite di Test TLS<br/>(TLS 1.3, TLS 1.2 ECDHE-GCM,<br/>TLS 1.2 Static RSA, TLS 1.2 CBC, TLS 1.1)"]

    subgraph DNS["Azure DNS — Zona delegata"]
        Zone["azure-sandbox.cloudstrategy.pagopa.it<br/>(delega NS da cloudstrategy.pagopa.it)"]
    end

    subgraph Lane1["Lane 1 — CDN Indipendente"]
        AFD["Azure Front Door Standard<br/>(Custom Domain + ManagedCertificate)<br/>Policy: TLS12_2023 / Customized"]
        AFDOrigin["Origin dedicato Microsoft-certified<br/>(scelta aperta: Storage Static / App Service)"]
        AFD -->|"HTTPS (CA Microsoft Trusted)"| AFDOrigin
    end

    subgraph Lane2["Lane 2 — Gateway Unificato (tutti i prodotti applicativi)"]
        AppGW["Application Gateway v2 (Standard_v2)<br/>Multi-listener SSL Profiles<br/>(es. coexist 20220101S / tls13 CustomV2)"]
        APIM["API Management<br/>(Developer_1 STv2)<br/>/api/health + passthrough"]
        AppSvc["App Service Linux<br/>(B1 — Mock HTTP Echo)"]
        AppStorage["Storage Account Backend<br/>(Standard_LRS — Static HTML)"]

        AppGW -->|"/api — HTTPS (TLS 1.3/1.2 auto)"| APIM
        AppGW -->|"/app — HTTPS (TLS 1.3/1.2 auto)"| AppSvc
        AppGW -->|"/static — HTTPS (TLS 1.3/1.2 auto)"| AppStorage
        APIM -->|"HTTPS passthrough"| AppSvc
    end

    subgraph Lane3["Lane 3 — Servizi PaaS Pubblici Diretti"]
        PubStorage["Storage Account Pubblico<br/>(*.blob.core.windows.net)"]
        PubKV["Key Vault Pubblico<br/>(*.vault.azure.net)"]
        PubEH["Event Hubs Pubblico<br/>(*.servicebus.windows.net)"]
        PubSB["Service Bus Pubblico<br/>(*.servicebus.windows.net)"]
    end

    Client --> AFD
    Client --> AppGW
    Client --> PubStorage
    Client --> PubKV
    Client --> PubEH
    Client --> PubSB
```

1. **Lane 1 — CDN Indipendente**: Azure Front Door Standard (`Standard_AzureFrontDoor`, in sostituzione di CDN Classic in dismissione) completamente scollegato da Application Gateway, con certificato gratuito gestito da Azure e policy TLS applicata su Custom Domain.
2. **Lane 2 — Entry Point Applicativo Unificato**: Application Gateway v2 (`Standard_v2`) davanti a tutti i prodotti applicativi, API e web (API Management, App Service Linux, Storage backend), con backend mock a manutenzione zero e routing basato su path (`/app`, `/api`, `/static`).
3. **Lane 3 — 4 Servizi PaaS Pubblici Diretti**: Storage Account, Key Vault, Event Hubs e Service Bus esposti pubblicamente senza gateway davanti, per dimostrare la postura TLS nativa gestita da Microsoft e i relativi limiti di configurabilità.

Ogni lane viene verificata esternamente con una suite automatizzata di handshake TLS e chiamate HTTP end-to-end.

## User Stories

1. Come security architect, voglio distinguere formalmente lo scambio chiavi Static RSA (`TLS_RSA_WITH_*`), il tipo di chiave del certificato server (RSA vs ECDSA) e la versione del protocollo (TLS 1.2 vs TLS 1.3), in modo che le raccomandazioni affrontino il vero rischio crittografico senza confondere i certificati RSA con le cipher suite Static RSA.
2. Come security architect, voglio dimostrare che TLS 1.3 e TLS 1.2 hardened (solo ECDHE + AEAD GCM) possono coesistere sugli entry point Azure, in modo che i client moderni negozino TLS 1.3 e i client legacy TLS 1.2 continuino a funzionare senza esporre cipher suite Static RSA o CBC.
3. Come security architect, voglio dimostrare dove è possibile imporre TLS 1.3-only e dove invece la piattaforma o il provider Terraform non lo consentono, in modo da presentare al management vincoli oggettivi prima di definire policy di migrazione aziendali.
4. Come cloud engineer, voglio una zona Azure DNS dedicata per `azure-sandbox.cloudstrategy.pagopa.it` delegata da `cloudstrategy.pagopa.it`, in modo da isolare record PoC, validazioni di certificati gestiti e test TLS dal DNS di produzione.
5. Come cloud engineer, voglio che la sequenza operativa di delega DNS (bootstrap zona → delega NS esterna → validazioni certificati) sia esplicita, in modo da evitare errori di validazione TXT/DNS-01 prima della propagazione NS.
6. Come cloud engineer, voglio Azure Front Door Standard completamente indipendente da Application Gateway, in modo da validare il TLS di edge CDN con certificato gestito gratuito senza accoppiare la validazione CA degli origin di Front Door ai certificati di Application Gateway.
7. Come cloud engineer, voglio usare Azure Front Door Standard al posto di Azure CDN Classic, in modo da basare la PoC su un servizio supportato (CDN Classic ha creazione bloccata e ritiro nel 2027).
8. Come cloud engineer, voglio che tutti gli altri prodotti applicativi (APIM, App Service Linux, Storage backend) passino attraverso Application Gateway v2, in modo da dimostrare la governance centralizzata di TLS 1.2/1.3 e cipher suite lato client.
9. Come cloud engineer, voglio confrontare su Application Gateway v2 profili SSL distinti per listener (`AppGwSslPolicy20220101S` vs `CustomV2`), in modo da verificare sullo stesso gateway sia la coesistenza hardened sia il blocco stretto TLS 1.3-only.
10. Come cloud engineer, voglio provisionare API Management su tier classico STv2 (`Developer_1`) anziché su Consumption o tier v2, in modo da avere accesso ai controlli nativi di disabilitazione delle cipher suite deboli (`security`).
11. Come cloud engineer, voglio provisionare App Service Linux su SKU Basic (`B1`), in modo da abilitare sia `minimum_tls_version` (`1.2` / `1.3`) sia `minimum_tls_cipher_suite` tramite `azurerm` 4.x.
12. Come cloud engineer, voglio uno Storage Account pubblico diretto in scope, in modo da dimostrare che negozia TLS 1.3 automaticamente ma impedisce `min_tls_version` superiore a `TLS1_2` e non espone alcun controllo sulle cipher suite.
13. Come cloud engineer, voglio un Key Vault pubblico diretto in scope, in modo da dimostrare che TLS 1.2/1.3 e PFS sono gestiti interamente dal front-end multi-tenant Microsoft senza parametri configurabili, con visibilità tramite diagnostic log (`AuditEvent`).
14. Come cloud engineer, voglio un namespace Event Hubs pubblico diretto in scope, in modo da verificare TLS 1.2/1.3 su HTTPS (e opzionalmente AMQP/Kafka) e documentare il gap di `azurerm` 4.x che espone solo `"1.2"` nonostante le API ARM supportino `"1.3"`.
15. Come cloud engineer, voglio un namespace Service Bus pubblico diretto in scope, in modo da verificare il supporto nativo di `minimum_tls_version` (`1.2` e `1.3`) in `azurerm` 4.x insieme alla gestione piattaforma delle cipher suite.
16. Come cloud engineer, voglio che l'intera infrastruttura usi esclusivamente risorse ufficiali `azurerm` 4.x senza moduli Terraform, in modo che ogni attributo TLS e cipher policy sia immediatamente trasparente e leggibile.
17. Come cloud engineer, voglio usare gli SKU minimi funzionali per ogni servizio, in modo da minimizzare i costi della PoC mantenendo attive tutte le funzionalità TLS da dimostrare.
18. Come cloud engineer, voglio una configurazione per ambiente `dev` gestita da uno script wrapper CLI standardizzato, in modo da eseguire init, plan, apply e destroy in modo ripetibile e portabile.
19. Come cloud engineer, voglio backend mock a zero manutenzione applicativa (container echo su App Service, endpoint `return-response` + passthrough su APIM, pagina statica HTML su Storage), in modo da dimostrare traffico HTTPS `200 OK` end-to-end senza scrivere codice applicativo custom.
20. Come client moderno TLS 1.3, voglio negoziare TLS 1.3 con cipher suite AEAD su tutti gli entry point e ricevere HTTP `200 OK`, in modo da confermare la prontezza alla migrazione.
21. Come client legacy TLS 1.2 con ECDHE e AES-GCM, voglio connettermi con successo agli endpoint in coesistenza hardened ma essere rifiutato dagli endpoint TLS 1.3-only, in modo da dimostrare empiricamente sia la retrocompatibilità sia l'impatto del cutover stretto.
22. Come client legacy TLS 1.2 che offre solo cipher suite Static RSA (`TLS_RSA_*`) o CBC, voglio che l'handshake fallisca sugli endpoint hardened, in modo da dimostrare l'eliminazione delle suite deboli.
23. Come client legacy TLS 1.1, voglio che la connessione venga rifiutata su ogni endpoint Azure, in modo da confermare la dismissione dei protocolli obsoleti.
24. Come security reviewer, voglio distinguere chiaramente i limiti intrinseci dei servizi Azure dai gap del provider Terraform `azurerm` 4.x e dai requisiti dei certificati per singolo servizio, in modo da evitare decisioni errate su IaC e PKI.
25. Come technical lead, voglio una separazione netta tra decisioni già consolidate e decisioni macro ancora aperte, in modo da riprendere la discussione nel nuovo repository senza ripetere scelte già approvate.

## Implementation Decisions

### 1. Modello di dominio TLS (decisione consolidata)

- **Static RSA Key Exchange (`TLS_RSA_WITH_*`)**: è la vulnerabilità su TLS 1.2 da eliminare (assenza di PFS, esposizione ad attacchi padding oracle).
- **Chiave del certificato server (RSA vs ECDSA)**: un certificato RSA 2048+ resta pienamente sicuro e valido sia con TLS 1.3 (firma RSA-PSS) sia con TLS 1.2 ECDHE (`TLS_ECDHE_RSA_WITH_AES_*_GCM_*`). Non va confuso con Static RSA key exchange.
- **Profilo Coesistenza Hardened**: TLS 1.3 abilitato e preferito + TLS 1.2 ristretto alle sole cipher suite ECDHE con AEAD GCM (zero `TLS_RSA_*`, zero `DHE`, zero `CBC`).
- **Profilo Strict TLS 1.3-Only**: versione minima del protocollo forzata a TLS 1.3, con rifiuto deterministico di qualsiasi client TLS 1.2.

### 2. Decisioni già consolidate (da non riaprire nel nuovo repository)

- **Scope servizi**: inclusi Application Gateway v2, Azure Front Door Standard, API Management (`Developer_1` STv2), App Service Linux (`B1`), Storage Account (`Standard_LRS`, backend + pubblico), Key Vault (`standard` pubblico), Event Hubs (pubblico), Service Bus (pubblico). Esclusi Static Web Apps, AKS Ingress e CDN Classic.
- **Topologia a 3 lane**: CDN (Front Door) indipendente da Application Gateway; tutti gli altri prodotti applicativi passano dietro Application Gateway; Storage, Key Vault, Event Hubs e Service Bus esposti pubblicamente come Lane 3.
- **DNS**: sottodominio `azure-sandbox.cloudstrategy.pagopa.it` delegato da `cloudstrategy.pagopa.it` a una Azure DNS Zone dedicata.
- **SKU**: minimi funzionali per ogni servizio in scope.
- **IaC**: solo risorse ufficiali `azurerm` 4.x, zero moduli Terraform, ambiente `dev`.
- **Mock e verifica**: approvati i 3 backend mock (container echo su App Service, `return-response` + passthrough su APIM, Static Website HTML su Storage) e la suite automatizzata di verifica TLS/HTTP.

### 3. Matrice tecnica verificata per gli 8 servizi (Azure Platform, Certificati e `azurerm` 4.x)

| Servizio | Lane | SKU PoC | Risorse ufficiali `azurerm` 4.x | TLS 1.3 | `min_tls = 1.3` | Controllo Cipher (`TLS_RSA_*`) | Certificato TLS | Vincoli e gap verificati (`azurerm` 4.x / Azure) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Azure Front Door** | Lane 1 (CDN indip.) | `Standard_AzureFrontDoor` | `azurerm_cdn_frontdoor_profile`, `azurerm_cdn_frontdoor_endpoint`, `azurerm_cdn_frontdoor_origin_group`, `azurerm_cdn_frontdoor_origin`, `azurerm_cdn_frontdoor_route`, `azurerm_cdn_frontdoor_custom_domain` | Sì (preferito) | **Sì su Azure API**, **NO in `azurerm` 4.x** | **Sì** (solo Custom Domain): `TLS12_2023` o `Customized` (`custom_ciphers`) | **Gratuito gestito Azure** (`ManagedCertificate`, validazione DNS TXT `_dnsauth`, solo RSA) | 1. Policy TLS attiva solo su Custom Domain (non su `*.azurefd.net`).<br/>2. `TLS12_2023` consente solo TLS 1.3 + `ECDHE_RSA_AES_{128,256}_GCM` (DHE ritirato il 1 aprile 2026).<br/>3. **Gap `azurerm` 4.x**: `tls.minimum_version` accetta solo `"TLS12"`.<br/>4. Origin HTTPS richiede CA nella **Microsoft Trusted CA List** (rifiuta self-signed/private CA); no ECDSA. |
| **Application Gateway v2** | Lane 2 (Gateway unificato) | `Standard_v2` | `azurerm_application_gateway` (`ssl_policy`, `ssl_profile`) | Sì (preferito) | **Sì** (`CustomV2`, `TLSv1_3`) | **Sì** per-listener: `AppGwSslPolicy20220101S` (TLS 1.3 + TLS 1.2 solo ECDHE-GCM) o `CustomV2` | **NO gestito Azure**: richiede Key Vault (via User-Assigned Managed Identity) o PFX | 1. Su `CustomV2` le cipher TLS 1.3 (`TLS_AES_128_GCM_SHA256`, `TLS_AES_256_GCM_SHA384`) sono obbligatorie/implicite.<br/>2. Vietato mischiare policy pre-2022 con `20220101*`/`CustomV2` sullo stesso gateway.<br/>3. **Leg backend non configurabile**: re-encryption verso backend usa automaticamente TLS 1.3 con fallback TLS 1.2 senza controllo cipher. |
| **API Management (APIM)** | Lane 2 (dietro App GW) | `Developer_1` (STv2) | `azurerm_api_management`, `azurerm_api_management_custom_domain` | Sì (default nuove istanze) | **NO** (nessun toggle `TLS 1.3-only`) | **Sì SOLO su tier classici STv2** (`Developer/Basic/Standard/Premium`) via blocco `security`; **NO** su `Consumption` o `v2` | Microsoft su `*.azure-api.net`; su custom domain `azurerm` 4.x richiede `key_vault_certificate_id` o PFX | 1. Provisioning `Developer_1` richiede ~30–45 minuti.<br/>2. Blocco `security` consente di disabilitare TLS 1.0/1.1 e singole suite deboli (`tls_rsa_*`, CBC, 3DES), ma non di disabilitare TLS 1.2.<br/>3. **Gap `azurerm` 4.x**: `azurerm_api_management_custom_domain` non espone il certificato gratuito gestito Azure. |
| **App Service (Linux)** | Lane 2 (dietro App GW) | `B1` (Basic) | `azurerm_service_plan`, `azurerm_linux_web_app`, `azurerm_app_service_managed_certificate` | Sì (+ PQC hybrid `X25519MLKEM768` auto) | **Sì** (`minimum_tls_version = "1.3"`) | **Sì** (Basic+): `minimum_tls_cipher_suite` (taglia tutte le suite inferiori, incl. `TLS_RSA_*` e CBC) | **Gratuito gestito Azure** su sottodomini (`azurerm_app_service_managed_certificate`) + Microsoft su `*.azurewebsites.net` | Controllo completo di protocollo e cipher suite direttamente in `site_config`. |
| **Storage Account** | Lane 2 (backend) & Lane 3 (pubblico) | `Standard_LRS` (`StorageV2`) | `azurerm_storage_account`, `azurerm_storage_blob` | Sì (negoziato auto) | **NO** (`min_tls_version` max = `"TLS1_2"`) | **NO** (gestite da piattaforma Microsoft) | Microsoft su `*.blob.core.windows.net` / `*.web.core.windows.net` (NO HTTPS nativo su custom domain) | Dimostra il limite di piattaforma che impone un reverse proxy/CDN per controllare TLS 1.3-only e cipher suite lato client. |
| **Key Vault** | Lane 3 (pubblico) | `standard` | `azurerm_key_vault`, `azurerm_key_vault_certificate` | Sì (negoziato auto, PFS attivo) | **NO** (nessun parametro configurabile) | **NO** (front-end multi-tenant Microsoft) | Microsoft su `*.vault.azure.net` | Zero configurazioni TLS esposte da ARM o `azurerm_key_vault`. Enforcement TLS 1.3 lato client; osservabilità via diagnostic log (`AuditEvent`, query KQL). |
| **Event Hubs** | Lane 3 (pubblico) | `Basic` o `Standard` *(da confermare)* | `azurerm_eventhub_namespace`, `azurerm_eventhub` | Sì (HTTPS, Kafka, AMQP; GA 31 ott 2024) | **Sì su ARM (`2022-01-01-preview`+)**, **NO in `azurerm` 4.x** | **NO** (gestite da piattaforma Microsoft) | Microsoft su `*.servicebus.windows.net` | 1. TLS 1.0/1.1 ritirati il 20 ott 2025.<br/>2. **Gap `azurerm` 4.x**: `minimum_tls_version` accetta solo `"1.2"`.<br/>3. Nota compatibilità: client Java legacy con Proton-J datato possono avere problemi con TLS 1.3 su AMQP. |
| **Service Bus** | Lane 3 (pubblico) | `Basic` o `Standard` *(da confermare)* | `azurerm_servicebus_namespace`, `azurerm_servicebus_queue` | Sì (HTTPS, AMQP) | **Sì** (`"1.2"` e `"1.3"` in `azurerm` 4.x) | **NO** (gestite da piattaforma Microsoft) | Microsoft su `*.servicebus.windows.net` | Supporta nativamente `minimum_tls_version = "1.3"` in `azurerm` 4.x. Stesso caveat Proton-J legacy su AMQP. |

### 4. Strategia DNS, sequenza operativa e contratto di routing

- **Zona DNS**: `azurerm_dns_zone` per `azure-sandbox.cloudstrategy.pagopa.it`.
- **Sequenza operativa obbligatoria (3 fasi)**:
  1. **Fase 1 (Bootstrap DNS)**: creare la Azure DNS Zone e leggere i 4 record NS assegnati da Azure.
  2. **Fase 2 (Delega esterna)**: configurare i 4 record NS per `azure-sandbox` sul DNS padre `cloudstrategy.pagopa.it` e attendere la propagazione.
  3. **Fase 3 (Validazioni TLS)**: solo dopo la propagazione NS possono completarsi la validazione automatica DNS TXT (`_dnsauth.cdn`) per il `ManagedCertificate` di Front Door e l'eventuale challenge DNS-01 di Let's Encrypt.
- **Hostname e record pianificati** *(soggetti a finalizzazione di Q9)*:
  - `cdn.azure-sandbox.cloudstrategy.pagopa.it` → `CNAME` verso endpoint Azure Front Door (+ `TXT` `_dnsauth.cdn`).
  - `coexist.azure-sandbox.cloudstrategy.pagopa.it` → `A` verso Public IP Application Gateway.
  - `tls13.azure-sandbox.cloudstrategy.pagopa.it` → `A` verso Public IP Application Gateway.
- **Contratto di routing su Application Gateway (Lane 2)**:
  - `/app` → App Service Linux (container HTTP echo, risposta `200 OK` JSON con header inoltrati).
  - `/api` → APIM (`GET /api/health` con policy `return-response` `200 OK` JSON + route di passthrough verso App Service).
  - `/static` → Storage Account backend (Static Website con pagina `index.html` caricata da Terraform).

### 5. Convenzioni Terraform e contratto ambiente `dev`

- Struttura flat a file numerati per dominio infrastrutturale (data sources, resource group & DNS, network, Key Vault & identità, backend applicativi, Application Gateway, Front Door, PaaS pubblici) più file condivisi di convenzione per `locals`, `variables`, `outputs` e `providers`.
- Zero moduli Terraform; tutte le risorse e gli attributi TLS devono restare espliciti e direttamente ispezionabili.
- Configurazione parametrizzata per ambiente `dev` composta dalla terna di configurazione di ambiente (`backend.ini`, `backend.tfvars`, `terraform.tfvars`) orchestrata da uno script CLI wrapper `terraform.sh` che risolve automaticamente backend e variabili dell'ambiente selezionato.

### 6. Decisioni macro aperte (bloccanti prima del passaggio a `ready-for-agent`)

Le seguenti **6 decisioni** sono intenzionalmente aperte per essere chiuse nella prosecuzione della discussione architetturale nel nuovo repository:

1. **Q8 — Strategia certificati per Application Gateway**:
   - Dato che Azure Front Door è **indipendente** da Application Gateway, cade il vincolo bloccante `Front Door → origin self-signed`.
   - Alternative aperte per i listener di Application Gateway:
     - **Opzione A**: Certificato pubblico gratuito **Let's Encrypt (RSA 2048)** per `*.azure-sandbox.cloudstrategy.pagopa.it` via DNS-01 su Azure DNS, importato in Key Vault (zero warning TLS, `curl` senza `-k`).
     - **Opzione B**: Certificato **Self-Signed** generato al 100% da `azurerm_key_vault_certificate` (`issuer = "Self"`), zero tool esterni, test con `openssl` / `curl -k`.
     - **Opzione C**: Certificato pubblico aziendale (BYO PFX) importato in Key Vault.
2. **Q9 — Matrice multi-listener A/B su Application Gateway e gestione gap `azurerm` 4.x**:
   - Confermare l'elenco definitivo dei listener su Application Gateway (`coexist` con `AppGwSslPolicy20220101S`, `tls13` con `CustomV2 TLSv1_3`, eventuale 3° listener o target separato `legacy-rsa` per demo comparativa "prima vs dopo", rispettando il divieto Azure di mischiare policy pre-2022 e `20220101*`/`CustomV2` sullo stesso gateway).
   - Decidere se mantenere il vincolo stretto **100% `azurerm` 4.x** documentando i due gap del provider (Front Door `minimum_version = "TLS13"` ed Event Hubs `minimum_tls_version = "1.3"`) come evidenze della PoC, oppure consentire override mirati con `azapi` solo su quei due campi.
3. **Scelta dell'origin della Lane 1 (CDN indipendente)**:
   - Scegliere l'origin leggero con certificato Microsoft Trusted CA dietro Azure Front Door Standard (es. lo Storage Account pubblico in modalità Static Website, un secondo Storage Static dedicato oppure un App Service dedicato).
4. **Esposizione di rete dei backend nella Lane 2 (dietro Application Gateway)**:
   - **Opzione A (PoC snella)**: mantenere raggiungibili gli hostname pubblici di default di APIM, App Service e Storage backend per eseguire test comparativi "endpoint nativo vs dietro Application Gateway" (evitando complessità VNet/Private Endpoint/APIM Internal).
   - **Opzione B (Enterprise-like)**: isolare i backend in VNet / Access Restrictions / Private Endpoint affinché solo Application Gateway possa raggiungerli (valutando impatto su subnet, Private DNS, costi e tempi di APIM Internal).
5. **SKU e configurazione di dettaglio dei 4 PaaS pubblici (Lane 3)**:
   - **Event Hubs**: `Basic` vs `Standard` (con `Standard` si abilita anche il test TLS su Kafka `:9093` oltre a HTTPS `:443` e AMQP `:5671`).
   - **Service Bus**: `Basic` vs `Standard`, e scelta tra un singolo namespace con toggle `minimum_tls_version` (`1.2` / `1.3`) oppure due namespace affiancati per confronto immediato.
   - **Key Vault**: verificare se condividere il Key Vault pubblico della Lane 3 con lo storage dei certificati di Application Gateway oppure mantenerne due separati.
6. **Q11 — Region Azure e Backend State Terraform (`env/dev`)**:
   - Confermare la region Azure target (es. `italynorth` vs `westeurope`) verificando la disponibilità di tutti gli SKU selezionati.
   - Scegliere tra remote state su Azure Storage (`backend "azurerm" {}` con `use_azuread_auth = true`) oppure state locale per la durata della PoC.

## Testing Decisions

### Controlli obbligatori

- **Seam di test black-box esterno**: testare ogni endpoint esclusivamente attraverso il proprio confine di rete pubblico (handshake TLS negoziato e risposta applicativa HTTP), mai tramite asserzioni sul testo sorgente HCL o su dettagli interni.
- **Suite automatizzata di verifica TLS e HTTP**: eseguire tramite CLI standard (`openssl s_client` e `curl`) la matrice `T1–T6` su ogni listener ed endpoint delle 3 lane:

| Caso di test | Probe (`openssl s_client` / `curl`) | Atteso su Coesistenza Hardened (App GW `20220101S`, AFD `TLS12_2023`, App Service, APIM) | Atteso su Strict `TLS 1.3-only` (App GW `CustomV2 TLSv1_3`, Service Bus `1.3`) | Atteso su PaaS pubblici gestiti da piattaforma (Storage, Key Vault, Event Hubs `1.2`) |
| --- | --- | --- | --- | --- |
| **T1 — TLS 1.3** | `-tls1_3` | **PASS** (cipher AEAD TLS 1.3) | **PASS** | **PASS** (negoziato dalla piattaforma) |
| **T2 — TLS 1.2 ECDHE + GCM** | `-tls1_2 -cipher ECDHE-RSA-AES256-GCM-SHA384:ECDHE-RSA-AES128-GCM-SHA256` | **PASS** | **FAIL** (handshake rifiutato) | **PASS** |
| **T3 — TLS 1.2 Static RSA** | `-tls1_2 -cipher AES256-GCM-SHA384:AES128-SHA256` | **FAIL** (Static RSA bloccato) | **FAIL** | **Osservazione empirica** (evidenza chiave della PoC) |
| **T4 — TLS 1.2 CBC** | `-tls1_2 -cipher ECDHE-RSA-AES256-SHA384` | **FAIL** su `20220101S` / `TLS12_2023` | **FAIL** | **Osservazione empirica** |
| **T5 — TLS 1.1 legacy** | `-tls1_1` | **FAIL** | **FAIL** | **FAIL** (ritirato su Azure) |
| **T6 — End-to-End HTTP** | `curl` su `/app`, `/api`, `/static` + CDN | **`200 OK`** (TLS 1.3 e TLS 1.2 ECDHE-GCM) | **`200 OK`** solo con TLS 1.3 | Verifica risposta endpoint HTTPS |

- **Validazione statica Terraform**: una volta implementato il codice nel repository di destinazione, eseguire `terraform fmt -check`, `terraform validate` e `terraform plan` su `env/dev` prima di qualsiasi apply.

### Valutazioni opzionali

- **Enumerazione completa delle cipher suite (`testssl.sh`)**: esecuzione di `testssl.sh` su ogni FQDN pubblico per produrre un report completo (downgrade protocolli, PFS, catena certificati) presentabile al management. Stato: **not-run**.
- **Probe TLS su protocolli messaging (AMQP / Kafka)**: verifica handshake TLS sulle porte `:5671` (AMQP per Event Hubs e Service Bus) e `:9093` (Kafka per Event Hubs) in aggiunta a HTTPS `:443`. Stato: **not-run**.
- **Provisioning live su Azure ed esecuzione test end-to-end**: applicazione della PoC su una subscription sandbox autorizzata ed esecuzione della suite `T1–T6` sugli endpoint reali. Stato: **not-run** (questa specifica non autorizza ancora alcun deploy su Azure).

### Seam proposti e prerequisiti irrisolti

- **Seam primario unico**: coppia `(FQDN pubblico, porta TCP)` per ciascun endpoint delle 3 lane (`:443` per tutti gli endpoint HTTPS; opzionalmente `:5671` e `:9093` per Event Hubs e Service Bus). Un singolo seam esterno verifica simultaneamente protocollo negoziato, cipher suite effettiva, catena certificati e routing applicativo.
- **Prerequisiti irrisolti prima dell'esecuzione**:
  - Chiusura delle 6 decisioni macro aperte elencate nella sezione `Implementation Decisions` (Q8, Q9, origin CDN, esposizione backend Lane 2, SKU Lane 3, Q11).
  - Completamento della delega NS di `azure-sandbox.cloudstrategy.pagopa.it` sul DNS padre `cloudstrategy.pagopa.it`.
  - Disponibilità di una subscription sandbox Azure autorizzata e credenziali operative per il provisioning e l'esecuzione dei test.

## Out of Scope

- Azure Static Web Apps e AKS Ingress Controller.
- Azure CDN Classic e Azure Front Door Classic (in dismissione).
- Workload applicativi di produzione, sviluppo di applicazioni custom o cutover di traffico di produzione.
- Modifiche al DNS di produzione `cloudstrategy.pagopa.it` diverse dalla sola delega NS del sottodominio `azure-sandbox.cloudstrategy.pagopa.it`.
- Creazione o utilizzo di moduli Terraform (interni o esterni).
- Provisioning su Azure o creazione di ticket implementativi prima della chiusura delle 6 decisioni macro aperte.

## Further Notes

- **Portabilità**: questa specifica non contiene riferimenti a repository specifici, percorsi locali o script interni e può essere trasferita direttamente nel repository infrastrutturale di destinazione.
- **Come riprendere nel nuovo repository**: ripartire direttamente dal punto **6. Decisioni macro aperte** (Q8, Q9, origin CDN, esposizione backend Lane 2, SKU Lane 3, Q11); le decisioni al punto **2. Decisioni già consolidate** sono già approvate.
- **Note operative chiave**:
  - Tenere in conto i ~30–45 minuti di provisioning di API Management `Developer_1` nella pianificazione delle sessioni di deploy/test.
  - Per Azure Key Vault, non esistendo una proprietà `minimum_tls_version`, la verifica dell'uso di TLS 1.3 da parte dei client in produzione si effettua tramite i Diagnostic Logs (`AuditEvent` su Log Analytics / KQL).
  - Per Event Hubs e Service Bus, considerare il vincolo di compatibilità dei client Java legacy basati su versioni datate di Proton-J prima di attivare `minimum_tls_version = "1.3"` in ambienti reali.

