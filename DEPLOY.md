# GSHub — Guia de Deploy com Docker + AWS EC2

Documento prático com todos os comandos pra:
1. Rodar o GSHub em Docker na sua máquina (Windows + Docker Desktop)
2. Subir pra produção numa instância EC2 da AWS
3. Manter o sistema em produção (atualizar, debugar, fazer backup)

---

## Sumário

- [Parte 1 — Visão geral](#parte-1--visão-geral)
- [Parte 2 — Pré-requisitos locais](#parte-2--pré-requisitos-locais)
- [Parte 3 — Arquivos novos no projeto](#parte-3--arquivos-novos-no-projeto)
- [Parte 4 — Rodando localmente](#parte-4--rodando-localmente)
- [Parte 5 — Comandos do dia a dia (local e prod)](#parte-5--comandos-do-dia-a-dia-local-e-prod)
- [Parte 6 — Provisionando a EC2 na AWS](#parte-6--provisionando-a-ec2-na-aws)
- [Parte 7 — Instalando Docker no EC2](#parte-7--instalando-docker-no-ec2)
- [Parte 8 — Deploy no EC2](#parte-8--deploy-no-ec2)
- [Parte 9 — HTTPS e domínio (recomendado em prod)](#parte-9--https-e-domínio-recomendado-em-prod)
- [Parte 10 — Manutenção em produção](#parte-10--manutenção-em-produção)
- [Parte 11 — Acessando bancos de dados](#parte-11--acessando-bancos-de-dados)
- [Parte 12 — Backup e restore](#parte-12--backup-e-restore)
- [Parte 13 — Troubleshooting comum](#parte-13--troubleshooting-comum)

---

## Parte 1 — Visão geral

### O que muda do setup atual

Hoje o GSHub roda via `python app.py` no terminal, com `.env` lido por código, sessões em `.flask_session/` e dados em `data/`. O resultado fica preso à sua máquina.

Com Docker:

- O app vira uma **imagem** (snapshot do Python + deps + código), reprodutível em qualquer lugar.
- Um **container** roda essa imagem. Pode subir/descer sem afetar a máquina host.
- **Volumes** guardam o que precisa persistir (dados, sessões), separados do container.
- Atualizar a app = rebuild da imagem + restart do container. O estado fica intacto.

### Arquitetura final

```
+----------------------------------------------------------+
|  Host (sua máquina Windows OU EC2 Linux na AWS)          |
|                                                          |
|  +----------------------------------------------------+  |
|  |  Container "gshub-app" (Linux, isolado)            |  |
|  |                                                    |  |
|  |  /app/         ← código (vem da imagem)            |  |
|  |  /app/data/    ← BIND MOUNT (estado da app)        |  |
|  |  /app/.flask_session/  ← VOLUME NOMEADO (sessões)  |  |
|  |                                                    |  |
|  |  gunicorn → escuta na porta 8050 (interna)         |  |
|  +----------------------------------------------------+  |
|         ↑ porta 8050 mapeada pra fora                    |
|                                                          |
|  ./data/  (host)  ────── bind ──────→ /app/data          |
|  gshub_flask_sessions ── volume ───→ /app/.flask_session |
|                                                          |
+----------------------------------------------------------+
                              ↑
                              | HTTP (dev: localhost:8050)
                              | HTTPS (prod: https://hub.gsat.com.br)
                              |
                          Usuários
```

### Por que não muda o código atual

Esse setup mantém **tudo do app intocado**: as URLs, callbacks, sessões, fluxos de admin e cliente continuam idênticos. Só o **empacotamento** muda.

---

## Parte 2 — Pré-requisitos locais

### 2.1 — Instalar Docker Desktop no Windows

1. Baixe o instalador em: https://www.docker.com/products/docker-desktop/
2. Rode o `.exe`, aceite os defaults (vai pedir WSL 2 — aceite).
3. Reinicie a máquina quando solicitado.
4. Abra o Docker Desktop pelo menu Iniciar — espere o ícone na bandeja virar "running" (verde).

### 2.2 — Verificar a instalação

Abra um PowerShell **novo** (depois da instalação) e rode:

```powershell
docker --version
docker compose version
docker run --rm hello-world
```

A última linha deve imprimir a mensagem "Hello from Docker!". Se imprimiu, está pronto.

### 2.3 — Configuração recomendada do Docker Desktop

Em Settings → Resources:
- **Memory:** pelo menos 4 GB (pandas + chromium consomem bem)
- **CPUs:** 2 ou mais
- **Disk image size:** 64 GB+ (imagens crescem)

Em Settings → General:
- Marque **"Use the WSL 2 based engine"** (mais rápido que Hyper-V)
- Marque **"Start Docker Desktop when you sign in to your computer"** se quiser que suba sozinho

---

## Parte 3 — Arquivos novos no projeto

Três arquivos foram adicionados na raiz do repo:

### 3.1 — `Dockerfile`

Define como construir a imagem do GSHub. Em duas fases:

- **builder:** instala toolchain (gcc, libpq-dev, unixodbc-dev) e roda `pip install` num prefixo isolado.
- **runtime:** parte de uma base limpa, instala só as libs de runtime (libpq5, unixodbc, chromium, fontes, tini), copia os pacotes Python do builder e o código da app.

O resultado é uma imagem menor (~900 MB-1 GB com chromium incluído).

Trecho importante — comando de inicialização:

```dockerfile
CMD ["gunicorn", "app:server",
     "--bind=0.0.0.0:8050",
     "--workers=1",
     "--threads=8",
     "--worker-class=gthread",
     "--timeout=120",
     "--graceful-timeout=30"]
```

**1 worker / 8 threads** (caches em memória ficam consistentes — `data/cache.py` e `data/rate_limit.py` mantêm estado em RAM por processo, então múltiplos workers quebrariam invalidação).

### 3.2 — `.dockerignore`

Lista de coisas que **não** entram na imagem: `venv/`, `__pycache__/`, `.env`, `.git/`, docs, logs. Sem isso o `docker build` copiaria 1+ GB de venv pra dentro da imagem.

### 3.3 — `docker-compose.yml`

Orquestra o container — define portas, volumes, env file, healthcheck. Em vez de digitar `docker run` com mil flags, você roda `docker compose up`.

Volumes definidos:

- `./data:/app/data` — **bind mount**. O diretório `data/` do projeto na sua máquina é a mesma coisa que `/app/data` dentro do container. Editou um JSON no host, o container vê na hora.
- `gshub_flask_sessions:/app/.flask_session` — **volume nomeado** (Docker gerencia). Sessões sobrevivem a recriação de container.

---

## Parte 4 — Rodando localmente

### 4.1 — Antes do primeiro `up`

Garanta que o `.env` existe na raiz (já existe — ele tem `SECRET_KEY`, `ADMIN_SENHA_HASH`, etc.). Se faltar algum campo, copie do `.env.example`.

### 4.2 — Primeiro build (demora ~3-5 min)

No PowerShell, dentro da pasta do projeto:

```powershell
docker compose build
```

Esse comando lê o `Dockerfile`, baixa a imagem base do Python, instala dependências, compila wheels, instala chromium, e produz a imagem `gshub:local`. Vai aparecer um monte de log — é normal.

### 4.3 — Subir

```powershell
docker compose up
```

Você verá os logs do gunicorn iniciando. Quando aparecer:

```
[INFO] Starting gunicorn 26.0.0
[INFO] Listening at: http://0.0.0.0:8050
```

abra o navegador em **http://localhost:8050** — o GSHub deve carregar igual ao que você vê hoje.

`Ctrl+C` no terminal para parar.

### 4.4 — Subir em background

```powershell
docker compose up -d
```

O `-d` é "detached" — solta no background. O terminal volta livre. Pra ver os logs:

```powershell
docker compose logs -f
```

### 4.5 — Parar

```powershell
docker compose down
```

Para o container e remove. **Os volumes persistem** — quando você subir de novo, os dados estarão lá.

### 4.6 — Confirmar que persistência funciona

Teste fundamental — execute uma vez antes de confiar:

1. `docker compose up -d`
2. Acesse http://localhost:8050, logue como admin
3. Crie uma operação de teste chamada "TESTE_DOCKER"
4. `docker compose down`
5. `docker compose up -d`
6. Volte em /admin/operacoes — "TESTE_DOCKER" deve estar lá

Se sumiu, o bind mount não está funcionando como esperado. Ver [Parte 13 — Troubleshooting](#parte-13--troubleshooting-comum).

---

## Parte 5 — Comandos do dia a dia (local e prod)

Todos esses comandos funcionam tanto na sua máquina Windows quanto no SSH do EC2.

### 5.1 — Status dos containers

```powershell
# Lista containers do projeto atual
docker compose ps

# Lista TODOS os containers do Docker (mesmo de outros projetos)
docker ps

# Inclui containers parados
docker ps -a
```

### 5.2 — Ver logs

```powershell
# Logs ao vivo do app, com follow
docker compose logs -f app

# Últimas 200 linhas
docker compose logs --tail=200 app

# Filtrar por nível
docker compose logs app | Select-String "ERROR"
```

No Linux (EC2) substitua `Select-String "ERROR"` por `grep ERROR`.

### 5.3 — Abrir um terminal **dentro** do container

Isso é o que você usa pra debugar, inspecionar arquivos, rodar scripts:

```powershell
docker compose exec app bash
```

Você cai num shell Bash dentro do container, como o usuário `gshub`, no diretório `/app`. Comandos típicos lá dentro:

```bash
# Listar arquivos de dados
ls -la data/

# Ver conteúdo de uma config
cat data/operacoes.json | head -50

# Ver variáveis de ambiente em uso
env | sort

# Sair
exit
```

### 5.4 — Rodar UM comando avulso no container (sem entrar no shell)

```powershell
# Executa um comando e sai. Útil pra scripts pontuais.
docker compose exec app python -c "from data import db_config; print(db_config.carregar())"

# Verificar versão de uma dependência
docker compose exec app python -c "import pandas; print(pandas.__version__)"
```

### 5.5 — Restart

```powershell
# Para e sobe de novo (mais lento, mais limpo)
docker compose down
docker compose up -d

# Restart sem desmontar (mais rápido)
docker compose restart app

# Restart só o container (mantém volumes/network)
docker compose restart
```

### 5.6 — Aplicar mudança de código

#### Mudança em código Python (`*.py`)
Rebuild da imagem é necessário porque o código é **copiado pra dentro** da imagem no build:

```powershell
docker compose build
docker compose up -d
```

Ou em um comando só:

```powershell
docker compose up -d --build
```

#### Mudança em `data/*.json` (configs editadas pela UI)
Já é bind mount — o container vê na hora. Nada a fazer.

#### Mudança em `requirements.txt`
Rebuild obrigatório:

```powershell
docker compose build --no-cache
docker compose up -d
```

O `--no-cache` força reinstalar tudo (não usar cache antigo de pip install).

### 5.7 — Inspecionar volumes

```powershell
# Lista todos os volumes
docker volume ls

# Detalhes do volume de sessões (caminho real no host)
docker volume inspect gshub_flask_sessions

# Listar arquivos dentro do volume de sessões (sem entrar no container)
docker run --rm -v gshub_flask_sessions:/data alpine ls -la /data
```

### 5.8 — Recursos consumidos pelo container

```powershell
# CPU, memória, rede, I/O — em tempo real
docker stats gshub-app

# Snapshot único
docker stats --no-stream
```

### 5.9 — Limpeza

```powershell
# Remove containers parados, imagens órfãs, networks não usadas
docker system prune

# Inclui volumes não referenciados (CUIDADO — pode apagar dados)
docker system prune --volumes

# Remove imagens antigas do gshub (depois de muitos rebuilds)
docker image prune
```

---

## Parte 6 — Provisionando a EC2 na AWS

### 6.1 — Criar conta AWS (se ainda não tem)

1. https://aws.amazon.com/pt/ → "Crie uma conta da AWS"
2. Cartão de crédito obrigatório, mas o **Free Tier** cobre instância t2.micro grátis por 12 meses
3. Confirme o e-mail e telefone

### 6.2 — Lançar a instância

No Console AWS → busque **EC2** → "Launch instance":

| Campo | Valor recomendado |
|---|---|
| **Name** | `gshub-prod` |
| **AMI** | Ubuntu Server 22.04 LTS (HVM), SSD Volume Type (free tier eligible) |
| **Instance type** | `t3.small` (2 vCPU, 2 GB) pra começar; suba pra `t3.medium` (4 GB) se notar lentidão com pandas |
| **Key pair** | Crie nova: `gshub-key` → baixe o `.pem` e **guarde em local seguro** (você não baixa de novo) |
| **Network settings** | Marcar "Allow SSH from your IP" + "Allow HTTPS from anywhere" + "Allow HTTP from anywhere" |
| **Storage** | 30 GB gp3 (cabe no free tier) |

Clique **Launch instance**.

### 6.3 — Anotar dados da instância

Após criada, vá em **Instances** → selecione `gshub-prod`:

- **Public IPv4 address** (algo como `54.207.123.45`) — você acessará por ele
- **Public IPv4 DNS** (algo como `ec2-54-207-123-45.sa-east-1.compute.amazonaws.com`) — alias do IP

### 6.4 — Security Group (firewall da AWS)

O Security Group criado no passo 6.2 deve ter as regras inbound:

| Type | Protocol | Port | Source | Pra que serve |
|---|---|---|---|---|
| SSH | TCP | 22 | Seu IP (`x.x.x.x/32`) | Você acessar pelo SSH |
| HTTP | TCP | 80 | 0.0.0.0/0 | Acesso público (Caddy redireciona pra 443) |
| HTTPS | TCP | 443 | 0.0.0.0/0 | Acesso público criptografado |

**Não** abra a porta 8050 publicamente — o gunicorn deve ficar atrás do reverse proxy.

Pra editar: Instances → selecione → aba "Security" → clique no Security Group → Edit inbound rules.

### 6.5 — Conectar via SSH

Coloque o `.pem` numa pasta segura na sua máquina. No PowerShell:

```powershell
# Ajustar permissões do .pem (Windows é chato com isso)
icacls gshub-key.pem /inheritance:r
icacls gshub-key.pem /grant:r "$($env:USERNAME):(R)"

# Conectar
ssh -i gshub-key.pem ubuntu@54.207.123.45
```

Substitua `54.207.123.45` pelo seu IP. Na primeira conexão ele pergunta se aceita a fingerprint — digite `yes`.

Você está dentro do Linux Ubuntu agora.

---

## Parte 7 — Instalando Docker no EC2

Dentro da sessão SSH (você é o usuário `ubuntu`):

### 7.1 — Atualizar o sistema

```bash
sudo apt-get update
sudo apt-get upgrade -y
```

### 7.2 — Instalar Docker (script oficial)

```bash
# Baixa e roda o script de instalação oficial
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
rm get-docker.sh
```

### 7.3 — Adicionar o usuário `ubuntu` ao grupo docker

Pra rodar `docker` sem `sudo`:

```bash
sudo usermod -aG docker ubuntu
```

**Importante:** saia do SSH (`exit`) e entre de novo pro grupo entrar em vigor.

### 7.4 — Verificar

```bash
docker --version
docker compose version
docker run --rm hello-world
```

### 7.5 — Configurar Docker pra iniciar com o sistema

```bash
sudo systemctl enable docker
sudo systemctl start docker
```

---

## Parte 8 — Deploy no EC2

### 8.1 — Instalar Git e clonar o repo

```bash
sudo apt-get install -y git

# Clonar (use HTTPS com PAT se for repo privado, ou configure deploy key)
cd /opt
sudo git clone https://github.com/SEU_USUARIO/gshub.git
sudo chown -R ubuntu:ubuntu gshub
cd gshub
```

Se o repo for privado e você quer usar SSH (deploy key):

```bash
ssh-keygen -t ed25519 -C "gshub-ec2"   # gerar chave
cat ~/.ssh/id_ed25519.pub              # copiar essa chave pública
# Cole no GitHub → Settings do repo → Deploy keys → "Add deploy key"
# Depois clone com URL ssh: git@github.com:SEU_USUARIO/gshub.git
```

### 8.2 — Criar o `.env` de produção

```bash
cd /opt/gshub
cp .env.example .env
nano .env
```

Preencha — **checklist completo de produção** (o que NÃO pode ficar no valor de dev):

**🔐 Segurança (obrigatório trocar):**

- `SECRET_KEY` — gere uma **nova** na EC2: `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`. Nunca reusar a de dev.
- `ADMIN_USUARIO` — `admin` (ou outro)
- `ADMIN_SENHA_HASH` — gere localmente (precisa do venv): `python -c "from auth import gerar_hash_senha; print(gerar_hash_senha('SUA_SENHA_FORTE'))"`. O default de dev é `admin/admin` — **trocar**.
- `DB_SENHA_*` — uma por conexão de banco externo (PostgreSQL/MySQL/SQL Server)

**🌐 HTTPS / proxy reverso (Caddy):**

- `HTTPS_ENABLED=1` — liga o cookie `Secure` **e** o `ProxyFix`. Sem isso, atrás do Caddy o rate-limit de senha enxerga o IP do proxy (não do cliente) e um brute-force trancaria todos os usuários.
- `DOMAIN=hub.seudominio.com.br` — domínio público com registro **A** apontando pro IP da EC2. O Caddy negocia o certificado Let's Encrypt sozinho.

**⚙️ Agendamento (Celery + Redis):**

- `USE_CELERY=1` — desliga o scheduler in-process; quem agenda a ingestão é o Celery Beat (containers `worker` + `beat` + `redis`).
- `CELERY_BROKER_URL=redis://redis:6379/0`

**🐞 Operação / debug:**

- `DASH_DEBUG=false` — **nunca** `true` em prod (expõe tracebacks).
- `LOG_LEVEL=INFO`

**📡 GS Acionamento (dashboard ao vivo, `/dashboard`):**

- `GS_BASE_URL` — **deixe no servidor de teste por enquanto** (`http://10.0.3.211:8000`). A API de dashboard ainda **não** está publicada no `gsacionamento.com` (todo `/api/` retorna 404). Quando ela subir em prod: trocar para `https://gsacionamento.com` (ou o host real da API) **e** gerar um `GS_ADMIN_TOKEN` novo contra produção — o atual é do servidor de teste e não vale lá.
- `GS_ADMIN_TOKEN` — token de admin do GS. Sem ele, `/dashboard` mostra "configuração pendente" (não quebra o resto do Hub).

Salve com `Ctrl+O`, `Enter`, `Ctrl+X`.

Proteja o arquivo:

```bash
chmod 600 .env
```

### 8.3 — Build da imagem no EC2

```bash
docker compose build
```

Demora ~5-8 min em t3.small (CPU limitada). Café.

### 8.4 — Subir

Em produção use os **dois** arquivos de compose: o base + o overlay de prod
(`docker-compose.prod.yml`), que adiciona o Caddy (80/443, HTTPS automático),
tira a porta 8050 da exposição pública e liga `HTTPS_ENABLED=1`. Sem o overlay,
sobe só a app na 8050 sem HTTPS — e o `DOMAIN`/`HTTPS_ENABLED` do `.env` não
têm efeito.

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

> Esse mesmo comando faz o build. Em t3.small demora ~5-8 min na 1ª vez.

### 8.5 — Verificar

```bash
docker compose ps
docker compose logs --tail=50 app
```

Se aparecer `Listening at: http://0.0.0.0:8050` e o healthcheck virar `healthy`, está rodando.

Teste o app pela porta 8050 da EC2 — temporariamente abra a 8050 no Security Group, ou rode pelo SSH:

```bash
curl -I http://localhost:8050/
```

Deve responder `HTTP/1.1 200 OK`. Depois disso, **feche a 8050 no Security Group** — vamos colocar o Caddy na frente.

---

## Parte 9 — HTTPS e domínio (recomendado em prod)

### 9.1 — Apontar um domínio para a EC2

Se você tem `hub.gsat.com.br` (exemplo), crie um registro **A** no DNS:

| Host | Tipo | Valor |
|---|---|---|
| `hub` | A | `54.207.123.45` (IP da EC2) |

DNS propaga em alguns minutos a algumas horas.

### 9.2 — Adicionar Caddy ao stack

Caddy = reverse proxy que **negocia certificado Let's Encrypt automaticamente**. Adicione ao `docker-compose.yml`:

```yaml
  caddy:
    image: caddy:2
    container_name: gshub-caddy
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config
    depends_on:
      - app

volumes:
  flask_sessions:
    name: gshub_flask_sessions
  caddy_data:
  caddy_config:
```

E crie `/opt/gshub/Caddyfile`:

```
hub.gsat.com.br {
    reverse_proxy app:8050

    # Headers de segurança básicos
    header {
        Strict-Transport-Security "max-age=31536000"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "strict-origin-when-cross-origin"
    }

    # Logs em stdout (vão pra docker logs)
    log {
        output stdout
    }
}
```

Pra Caddy alcançar o app pelo nome `app`, ele precisa estar na mesma network. Adicione no compose:

```yaml
networks:
  default:
    name: gshub_net
```

(Já é o default se ambos serviços estiverem no mesmo arquivo, então geralmente não precisa.)

E **remova** o `ports: - "8050:8050"` do serviço `app` — ele só precisa estar acessível **dentro** do Docker, não pra fora. O Caddy faz a ponte.

Suba:

```bash
docker compose up -d
docker compose logs -f caddy
```

Caddy vai logar `certificate obtained successfully` em alguns segundos. Acesse https://hub.gsat.com.br — deve funcionar com cadeado verde.

### 9.3 — Alternativa: sem domínio, só IP

Se você só quer testar via IP (`http://54.207.123.45`), pule o Caddy e troque o mapeamento no compose pra `80:8050`. Sem HTTPS, mas funciona.

---

## Parte 10 — Manutenção em produção

### 10.1 — Deployar uma nova versão

Workflow típico:

```bash
# No EC2, dentro de /opt/gshub
cd /opt/gshub

# Puxa código novo
git pull

# Rebuild + restart (down/up garante config atualizada)
docker compose build
docker compose up -d

# Confirma
docker compose ps
docker compose logs --tail=30 app
```

Se a mudança foi **só em arquivos de `data/` ou no `.env`**, não precisa rebuild — só restart:

```bash
docker compose restart app
```

### 10.2 — Reverter pra versão anterior

```bash
cd /opt/gshub
git log --oneline -10            # ver últimos commits
git checkout COMMIT_HASH         # voltar pra commit específico
docker compose build
docker compose up -d
```

Pra voltar pra branch `main`:

```bash
git checkout main
```

### 10.3 — Ver consumo de recursos

```bash
docker stats --no-stream
df -h                # disco do host
free -h              # RAM do host
```

### 10.4 — Reiniciar a EC2 inteira

```bash
sudo reboot
```

Depois do reboot, Docker sobe sozinho (você habilitou em 7.5), e os containers com `restart: unless-stopped` voltam automaticamente. Verifique:

```bash
ssh -i gshub-key.pem ubuntu@54.207.123.45
docker compose ps
```

---

## Parte 11 — Acessando bancos de dados

### 11.1 — SQLite (arquivo local em `data/raw/`)

O GSHub usa SQLite pro `dashboard.db` (e talvez outros). Pra inspecionar:

```bash
# Entrar no container
docker compose exec app bash

# Dentro do container:
apt-get update && apt-get install -y sqlite3   # primeira vez (não persistirá após rebuild)
# OU rodar via Python pra não instalar pacote:
python3
>>> import sqlite3
>>> conn = sqlite3.connect("data/raw/dashboard.db")
>>> cur = conn.cursor()
>>> cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
>>> print(cur.fetchall())
>>> cur.execute("SELECT * FROM nome_da_tabela LIMIT 5")
>>> print(cur.fetchall())
>>> exit()
```

**Forma mais limpa** — instale `sqlite3` no host (EC2) e abra o arquivo direto pelo bind mount:

```bash
# No host EC2 (não dentro do container)
sudo apt-get install -y sqlite3
sqlite3 /opt/gshub/data/raw/dashboard.db

# Dentro do prompt sqlite>
.tables                          # lista tabelas
.schema nome_da_tabela           # mostra DDL da tabela
SELECT COUNT(*) FROM nome_da_tabela;
.quit
```

Funciona porque o bind mount expõe o `.db` no host.

### 11.2 — PostgreSQL / MySQL / SQL Server externos

Se a operação usa banco remoto configurado em `db_configs.json`, você pode testar conexão **de dentro do container**:

```bash
docker compose exec app python3 -c "
from data import db_config, db_source
import pandas as pd

# Listar conexões cadastradas
print('Conexões:', db_config.carregar())

# Tentar ler dados de uma conexão específica
df = db_source.DatabaseDataSource().ler('NOME_DA_OPERACAO')
print('Linhas:', len(df))
print('Colunas:', list(df.columns))
print(df.head())
"
```

#### Cliente PostgreSQL CLI
Dentro do container já tem o `libpq5`, mas não o `psql`. Pra usar:

```bash
docker compose exec app bash
# Dentro do container:
apt-get update && apt-get install -y postgresql-client
psql -h HOST -U USUARIO -d DATABASE
```

(Reinstalado a cada container novo. Pra ter permanentemente, adicione `postgresql-client` no Dockerfile.)

#### Cliente MySQL CLI

```bash
docker compose exec app bash
apt-get update && apt-get install -y default-mysql-client
mysql -h HOST -u USUARIO -p DATABASE
```

#### Cliente SQL Server CLI (sqlcmd)

Já vem com o `msodbcsql18` que você instala no Dockerfile. Adicione o `mssql-tools`:

```bash
docker compose exec app bash
ACCEPT_EULA=Y apt-get install -y mssql-tools18
/opt/mssql-tools18/bin/sqlcmd -S HOST -U USUARIO -P SENHA
```

### 11.3 — Testar acessibilidade de rede

Se um banco externo não conecta, confira:

```bash
# Da EC2 (host), testar conectividade TCP
nc -zv HOST_DO_BANCO PORTA
# Ex: nc -zv db-tags.gsat.local 5432

# De dentro do container (mesma coisa)
docker compose exec app bash
apt-get install -y netcat-traditional
nc -zv HOST_DO_BANCO PORTA
```

Se `nc` falha **da EC2 mas funciona da sua máquina local**, o problema é Security Group ou VPN — a EC2 pode não ter rota até o banco interno.

---

## Parte 12 — Backup e restore

### 12.1 — O que precisa de backup

- **`/opt/gshub/data/`** — toda a configuração editável + uploads + sqlite. Esse é o **estado** do app.
- **`gshub_flask_sessions`** (volume Docker) — sessões ativas. Backup útil se você não quer deslogar usuários, mas não é crítico.
- **`.env`** — guarde uma cópia **fora** do servidor (gerenciador de senhas, vault interno). Sem ele, o app não sobe.

O **código** não precisa de backup — está no Git.

### 12.2 — Backup manual (one-shot)

```bash
# No EC2
cd /opt/gshub
sudo tar czf /tmp/gshub-data-$(date +%Y%m%d-%H%M).tar.gz data/

# Baixar pra sua máquina
# (do seu PowerShell)
scp -i gshub-key.pem ubuntu@54.207.123.45:/tmp/gshub-data-*.tar.gz .
```

### 12.3 — Backup automático diário (cron)

```bash
sudo nano /etc/cron.daily/gshub-backup
```

Conteúdo:

```bash
#!/bin/bash
set -e

BACKUP_DIR="/var/backups/gshub"
mkdir -p "$BACKUP_DIR"

# Snapshot dos dados
tar czf "$BACKUP_DIR/data-$(date +%Y%m%d).tar.gz" -C /opt/gshub data

# Mantém só os últimos 14 dias
find "$BACKUP_DIR" -name 'data-*.tar.gz' -mtime +14 -delete
```

```bash
sudo chmod +x /etc/cron.daily/gshub-backup
```

Pra mandar os backups pra fora da EC2 (S3, por exemplo), instale a AWS CLI e adicione no fim do script:

```bash
aws s3 cp "$BACKUP_DIR/data-$(date +%Y%m%d).tar.gz" s3://meu-bucket-backups/gshub/
```

### 12.4 — Restore

```bash
# Parar o app
cd /opt/gshub
docker compose down

# Restaurar
sudo tar xzf /tmp/gshub-data-20260521-1430.tar.gz -C /opt/gshub/

# Verificar permissões
sudo chown -R ubuntu:ubuntu /opt/gshub/data

# Subir
docker compose up -d
```

---

## Parte 13 — Troubleshooting comum

### 13.1 — `docker compose up` não funciona, container morre logo

Veja o log:

```powershell
docker compose logs app
```

Causas frequentes:

| Sintoma no log | Causa | Fix |
|---|---|---|
| `KeyError: 'SECRET_KEY'` | `.env` faltando ou não lido | Confirme que `.env` está na raiz e tem `SECRET_KEY=...` |
| `Permission denied: '/app/data/...'` | Bind mount com permissões erradas | No EC2: `sudo chown -R ubuntu:ubuntu /opt/gshub/data` |
| `port is already allocated` | Outra coisa está usando a 8050 | `docker compose down` ou mate o processo na 8050 |
| `pyodbc.OperationalError` | Driver SQL Server não funciona | Confirme que `msodbcsql18` está no Dockerfile e foi rebuilded |
| `ImportError: ...` | Dependência faltando no requirements | Adicione no `requirements.txt`, `docker compose build --no-cache` |

### 13.2 — Build trava em "Installing chromium"

Chromium é grande (~300 MB). Em conexões ruins pode levar muito tempo. Café. Se realmente travar (sem progresso por 10 min):

```powershell
docker compose build --no-cache --progress=plain
```

O `--progress=plain` mostra logs detalhados, ajudando a entender em que ponto está.

### 13.3 — App não responde mas `docker compose ps` diz "running"

O container está vivo mas o gunicorn pode estar travado. Veja:

```bash
docker compose logs --tail=100 app
docker stats --no-stream
```

Se CPU está em 100% constante, algum callback está rodando em loop. Restart:

```bash
docker compose restart app
```

### 13.4 — Mudei `data/operacoes.json` no host mas o app não vê

Possíveis causas:

- Cache da app em memória (TTL de 3h em `data/cache.py`) — espere ou reinicie o container
- Bind mount não tá ativo: confirme com

```powershell
docker compose exec app cat data/operacoes.json
```

Se isso difere do arquivo no host, o bind mount falhou. Refaça `docker compose down && docker compose up -d`.

### 13.5 — "Disco cheio" no EC2

```bash
# Ver uso
df -h
docker system df

# Limpar imagens, containers, networks órfãos
docker system prune -a

# Limpar volumes não referenciados (CUIDADO)
docker volume prune

# Ver maiores arquivos
du -h /opt/gshub | sort -h | tail -20
```

### 13.6 — Como ver QUAL versão (commit) está rodando

```bash
cd /opt/gshub
git log -1 --oneline
```

### 13.7 — Apagar tudo e começar do zero (drástico)

```bash
cd /opt/gshub
docker compose down -v          # -v remove volumes!
docker rmi gshub:local          # remove imagem
sudo rm -rf data/
git checkout -- data/           # restaura data/ do repo
docker compose build --no-cache
docker compose up -d
```

Use **só** quando o ambiente estiver corrompido sem recuperação.

---

## Apêndice — Resumo das portas

| Porta | Onde | Pra que | Aberta pra quem |
|---|---|---|---|
| 22 | EC2 host | SSH | Só seu IP |
| 80 | EC2 host | HTTP (Caddy redireciona pra 443) | Mundo |
| 443 | EC2 host | HTTPS (Caddy) | Mundo |
| 8050 | Container | Gunicorn (interno do Docker) | Só rede interna do Docker |

---

## Apêndice — Resumo dos volumes/diretórios persistentes

| Path no host (EC2) | Path no container | Conteúdo |
|---|---|---|
| `/opt/gshub/data/` | `/app/data/` | JSONs, uploads, SQLite |
| Volume Docker `gshub_flask_sessions` | `/app/.flask_session/` | Sessões Flask |
| `/opt/gshub/.env` | `(env vars no processo)` | Segredos |
| `/var/backups/gshub/` | — | Backups automáticos |

---

## Apêndice — Cheatsheet

```bash
# Subir
docker compose up -d

# Parar
docker compose down

# Logs (live)
docker compose logs -f app

# Shell dentro do container
docker compose exec app bash

# Restart
docker compose restart app

# Update pra nova versão
git pull && docker compose build && docker compose up -d

# Backup rápido
sudo tar czf ~/backup-$(date +%F).tar.gz /opt/gshub/data

# Ver consumo
docker stats --no-stream

# Limpar lixo
docker system prune
```
