# Deploy no Dockploy

Este projeto sobe no Dockploy com:

- App: `madereiraraiz`
- Imagem: `ghcr.io/marcos-frs/madereiraraiz:latest`
- Dominio: `madereiraiz.mfatendimento.online`
- Banco recomendado: `PostgreSQL`

## 1. Criar o banco no Dockploy

Em `Databases`, crie um banco com estes valores:

- `Select a database`: `PostgreSQL`
- `Name`: `madereiraraiz-db`
- `App Name`: `madereiraraiz-db`
- `Description`: `Banco PostgreSQL do site Madeireira Raiz`
- `Database Name`: `madereiraraiz`
- `Database User`: `madereiraraiz`
- `Database Password`: crie uma senha forte
- `Docker image`: `postgres:16-alpine`

Depois de criar, anote a conexao interna. Se o host interno nao aparecer pronto, use este formato:

```env
DATABASE_URL=postgresql://madereiraraiz:SENHA_DO_BANCO@madereiraraiz-db:5432/madereiraraiz
```

Observacao:

- O app usa PostgreSQL para `catalogo`, `configuracoes` e `financeiro`.
- As imagens enviadas pelo painel ficam em `/app/data/uploads`, entao mantenha o volume do app.

## 2. Publicar a imagem no GHCR

No seu computador:

```bash
docker login ghcr.io -u marcos-frs
docker build -t ghcr.io/marcos-frs/madereiraraiz:latest .
docker push ghcr.io/marcos-frs/madereiraraiz:latest
```

Se quiser com versao tambem:

```bash
docker tag ghcr.io/marcos-frs/madereiraraiz:latest ghcr.io/marcos-frs/madereiraraiz:2026-06-01
docker push ghcr.io/marcos-frs/madereiraraiz:2026-06-01
```

## 3. Criar o app no Dockploy

Crie um novo app com nome:

- `madereiraraiz`

Use o compose de [dockploy.compose.yaml](./dockploy.compose.yaml).

Se preferir colar diretamente no Dockploy, use:

```yaml
services:
  app:
    image: ghcr.io/marcos-frs/madereiraraiz:latest
    container_name: madereiraraiz-app
    restart: unless-stopped
    environment:
      PORT: 8000
      SITE_URL: https://madereiraiz.mfatendimento.online
      PANEL_USER: admin
      PANEL_PASSWORD: TROQUE_POR_UMA_SENHA_FORTE
      PANEL_ROLE: Administrador
      DATABASE_URL: postgresql://madereiraraiz:SENHA_DO_BANCO@madereiraraiz-db:5432/madereiraraiz
      SESSION_TTL_SECONDS: 43200
      HSTS_MAX_AGE: 86400
    volumes:
      - madereiraraiz_data:/app/data

volumes:
  madereiraraiz_data:
```

Antes de fazer deploy:

- Troque `PANEL_PASSWORD`
- Troque a senha dentro de `DATABASE_URL`
- Confirme que o host do banco esta correto

## 4. Configurar o dominio no Dockploy

Em `Domains`, configure assim:

- `Service Name`: `app`
- `Host`: `madereiraiz.mfatendimento.online`
- `Path`: `/`
- `Internal Path`: `/`
- `Strip Path`: desativado
- `Container Port`: `8000`
- `HTTPS`: ativado
- `Certificate Provider`: `Let's Encrypt`

Importante:

- Seu app escuta na porta `8000`, nao `3000`.
- Depois de alterar dominio, faca `Redeploy`.

## 5. Variaveis obrigatorias

Use estas variaveis no app:

```env
PORT=8000
SITE_URL=https://madereiraiz.mfatendimento.online
PANEL_USER=admin
PANEL_PASSWORD=UMA_SENHA_FORTE
PANEL_ROLE=Administrador
DATABASE_URL=postgresql://madereiraraiz:SENHA_DO_BANCO@madereiraraiz-db:5432/madereiraraiz
SESSION_TTL_SECONDS=43200
HSTS_MAX_AGE=86400
```

## 6. Acesso ao painel

Depois do deploy:

- Site: `https://madereiraiz.mfatendimento.online`
- Painel: `https://madereiraiz.mfatendimento.online/painel`

Login:

- `Codigo`: valor de `PANEL_USER` (padrao `admin` se nao definir)
- `Senha`: valor de `PANEL_PASSWORD`

## 7. O que a app faz no primeiro boot

No primeiro boot a app:

- cria a tabela `app_state` no PostgreSQL
- cria o registro inicial com os dados do site
- cria a pasta `/app/data/uploads`

Nao precisa rodar migracao manual.

## 8. Quando atualizar o site

Sempre que mudar o codigo:

```bash
docker build -t ghcr.io/marcos-frs/madereiraraiz:latest .
docker push ghcr.io/marcos-frs/madereiraraiz:latest
```

Depois no Dockploy:

- abra o app `madereiraraiz`
- clique em `Redeploy`

## 9. Checklist final

- Banco PostgreSQL criado
- `DATABASE_URL` apontando para o banco correto
- Imagem enviada para `ghcr.io/marcos-frs/madereiraraiz:latest`
- Dominio com porta `8000`
- HTTPS ativo
- Volume `/app/data` ativo
