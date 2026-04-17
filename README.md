# DFImoveis

Projeto com API (FastAPI), scraper (Selenium) e dashboard (Streamlit) para imóveis do DF.

## Requisitos

- Python 3.11+
- `uv` instalado
- MySQL 8+
- Google Chrome (necessario para o scraper)

## Passo a passo (primeira execucao)

1. **Banco de dados**  
   Execute o script `criar_banco.sql` no MySQL (Workbench ou CLI) para criar a base e tabelas.

2. **Variaveis de ambiente**  
   Copie o arquivo e ajuste as credenciais do MySQL:
   ```bash
   cp .env.example .env
   ```
   Edite `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`.

3. **Dependencias**  
   ```bash
   uv sync
   ```

4. **Subir a API**  
   ```bash
   uv run uvicorn main:app --reload
   ```
   A API fica em `http://localhost:8000`.

5. **Rodar o scraper (opcional, para popular o banco)**  
   ```bash
   uv run python webScrapper.py
   ```
   O scraper grava direto no MySQL. A API nao precisa estar rodando para o scraper funcionar.

6. **Subir o Streamlit** (em outro terminal)  
   ```bash
   uv run streamlit run app_streamlit.py
   ```
   O dashboard consome a API, entao ela deve estar em execucao.
