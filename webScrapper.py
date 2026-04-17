import time
import re
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import StaleElementReferenceException
from webdriver_manager.chrome import ChromeDriverManager

# Importa conexão e models do projeto
from database import SessionLocal
import models

BASE_DIR = Path(__file__).parent.resolve()

#  PARÂMETROS DA BUSCA — altere aqui conforme necessário
#           ------------------------
TIPO_OPERACAO = "ALUGUEL"      # ALUGUEL ou VENDA
TIPO_IMOVEL   = "CASA"  # APARTAMENTO ou CASA
ESTADO        = "DF"
CIDADE        = "PLANO PILOTO"
BAIRRO        = "TODOS"    # ou "ASA SUL", "TODOS", etc.

URL = "https://www.dfimoveis.com.br/"


# ══════════════════════════════════════════════════════════════
#  FUNÇÕES AUXILIARES
# ══════════════════════════════════════════════════════════════

def extrair_numero(texto: str) -> float | None:
    """Extrai o primeiro número float de uma string."""
    if not texto:
        return None
    nums = re.findall(r"[\d.,]+", texto.replace(".", "").replace(",", "."))
    for n in nums:
        try:
            return float(n)
        except ValueError:
            continue
    return None


def extrair_imobiliaria(card) -> str | None:
    seletores = [
        (By.CLASS_NAME, "nome-imobiliaria"),
        (By.CLASS_NAME, "imobiliaria"),
        (By.CLASS_NAME, "imobiliaria-name"),
        (By.CLASS_NAME, "company-name"),
        (By.CSS_SELECTOR, "[data-imobiliaria]"),
    ]
    for by, seletor in seletores:
        try:
            txt = card.find_element(by, seletor).text.strip()
            if txt:
                return txt
        except Exception:
            continue

    try:
        el = card.find_element(
            By.XPATH,
            ".//*[contains(text(),'Imobiliária') or contains(text(),'Imobiliaria')]",
        )
        txt = el.text.strip()
        if txt:
            txt = re.sub(r"(?i)^imobiliaria\\s*:?\\s*", "", txt).strip()
            if txt:
                return txt
    except Exception:
        pass

    try:
        for el in card.find_elements(By.CSS_SELECTOR, "[class*='imobili'], [class*='imob']"):
            txt = el.text.strip()
            if txt:
                txt = re.sub(r"(?i)^imobiliaria\\s*:?\\s*", "", txt).strip()
                if txt:
                    return txt
    except Exception:
        pass

    return None


def garantir_tipo_operacao(db, nome: str) -> models.TipoOperacao:
    obj = db.query(models.TipoOperacao).filter_by(nome_operacao=nome.upper()).first()
    if not obj:
        obj = models.TipoOperacao(nome_operacao=nome.upper())
        db.add(obj)
        db.commit()
        db.refresh(obj)
    return obj


def garantir_tipo_imovel(db, nome: str) -> models.TipoImovel:
    obj = db.query(models.TipoImovel).filter_by(nome_tipo_imovel=nome.upper()).first()
    if not obj:
        obj = models.TipoImovel(nome_tipo_imovel=nome.upper())
        db.add(obj)
        db.commit()
        db.refresh(obj)
    return obj


def garantir_imobiliaria(db, nome: str) -> models.Imobiliaria:
    if not nome:
        nome = "Não informada"
    obj = db.query(models.Imobiliaria).filter_by(nome_imobiliaria=nome).first()
    if not obj:
        obj = models.Imobiliaria(nome_imobiliaria=nome)
        db.add(obj)
        db.commit()
        db.refresh(obj)
    return obj


def selecionar_filtro(driver, wait, filtro_id: str, valor: str, obrigatorio: bool = True):
    """Seleciona valor em um filtro por id (select nativo ou select2)."""
    for tentativa in range(3):
        try:
            campo = wait.until(EC.presence_of_element_located((By.ID, filtro_id)))
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", campo)

            if campo.tag_name.lower() == "select":
                if filtro_id in ("cidades", "bairros"):
                    wait.until(lambda d: len(Select(d.find_element(By.ID, filtro_id)).options) > 1)

                select = Select(driver.find_element(By.ID, filtro_id))
                opcoes = [o.text.strip() for o in select.options if o.text.strip()]
                alvo = valor.strip().upper()
                escolhido = next((o for o in opcoes if o.upper() == alvo), None)
                if not escolhido:
                    escolhido = next((o for o in opcoes if alvo in o.upper()), None)

                if not escolhido:
                    raise ValueError(f"Valor '{valor}' não encontrado em {filtro_id}. Opções: {opcoes[:10]}")

                select.select_by_visible_text(escolhido)
                driver.execute_script(
                    "arguments[0].dispatchEvent(new Event('change', {bubbles:true}));",
                    driver.find_element(By.ID, filtro_id),
                )
                return

            # fallback para select2
            campo_id = f"select2-{filtro_id}-container"
            container = wait.until(EC.element_to_be_clickable((By.ID, campo_id)))
            try:
                container.click()
            except Exception:
                print(f"  ⚠ Clique nativo falhou em '{campo_id}', tentando via JavaScript.")
                driver.execute_script("arguments[0].click();", container)

            busca = wait.until(EC.visibility_of_element_located((By.CLASS_NAME, "select2-search__field")))
            busca.send_keys(Keys.CONTROL, "a")
            busca.send_keys(Keys.BACKSPACE)
            busca.send_keys(valor)
            wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "li.select2-results__option"))
            )
            busca.send_keys(Keys.ENTER)
            return
        except StaleElementReferenceException as e:
            if tentativa == 2:
                if obrigatorio:
                    raise
                print(f"  ⚠ Não foi possível selecionar '{filtro_id}={valor}': {e}")
                return
            time.sleep(0.5)
        except Exception as e:
            if obrigatorio:
                raise
            print(f"  ⚠ Não foi possível selecionar '{filtro_id}={valor}': {e}")
            return


def aguardar_combo_dependente(driver, wait, filtro_id: str):
    """Aguarda combo dependente ficar habilitado e com opções carregadas."""
    wait.until(lambda d: d.find_element(By.ID, filtro_id).is_enabled())
    wait.until(lambda d: len(Select(d.find_element(By.ID, filtro_id)).options) > 1)


def salvar_imovel(db, dado: dict, tipo_op_id: int, tipo_im_id: int, imob_id: int):
    """Salva um imóvel no banco, evitando duplicatas pela URL do anúncio."""
    endereco = dado.get("endereco") or "Endereço não informado"
    url_anuncio = dado.get("url_anuncio") or ""

    # Evita duplicata pela URL do anúncio (identificador único do site)
    if url_anuncio:
        existente = db.query(models.Imovel).filter_by(endereco=url_anuncio).first()
        if existente:
            print(f"  ↩ Já existe: {endereco[:60]}")
            return False
        chave = url_anuncio  # usa URL como endereço-chave único
    else:
        # fallback: endereço + preço como chave
        existente = db.query(models.Imovel).filter_by(
            endereco=endereco,
            tipo_operacao_id=tipo_op_id
        ).first()
        if existente:
            print(f"  ↩ Já existe: {endereco[:60]}")
            return False
        chave = endereco

    imovel = models.Imovel(
        endereco=endereco,
        tamanho_m2=dado.get("tamanho_m2"),
        preco=dado.get("preco") or 0.0,
        quartos=dado.get("quartos"),
        vagas=dado.get("vagas"),
        suites=dado.get("suites"),
        imobiliaria_id=imob_id,
        tipo_operacao_id=tipo_op_id,
        tipo_imovel_id=tipo_im_id,
    )
    db.add(imovel)
    db.commit()
    print(f"  ✔ Salvo: {endereco[:60]} | R$ {dado.get('preco')}")
    return True


# ══════════════════════════════════════════════════════════════
#  SCRAPPER PRINCIPAL
# ══════════════════════════════════════════════════════════════

def rodar_scrapper():
    db = SessionLocal()

    # Garante que tipos existem no banco
    tipo_op  = garantir_tipo_operacao(db, TIPO_OPERACAO)
    tipo_im  = garantir_tipo_imovel(db, TIPO_IMOVEL)
    # Configura o Chrome padrão
    options = Options()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--start-maximized")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument("--disable-infobars")

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)

    # Remove flag webdriver do navigator para evitar detecção
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
        "source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    })

    wait = WebDriverWait(driver, 20)

    total_salvos = 0
    total_vistos = 0

    try:
        driver.get(URL)

        # Limpa cookies/storage
        try:
            driver.delete_all_cookies()
            driver.execute_script("window.localStorage.clear();")
            driver.execute_script("window.sessionStorage.clear();")
            driver.get(URL)
            time.sleep(2)
        except:
            pass

        # Aceita cookies se aparecer
        try:
            btn = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.ID, "btn-lgpd"))
            )
            btn.click()
            time.sleep(1)
        except:
            pass

        # Garante a aba correta de operação (VENDA/ALUGUEL)
        aba_id = "aluguel-tab" if TIPO_OPERACAO.upper() == "ALUGUEL" else "venda-tab"
        try:
            aba = wait.until(EC.element_to_be_clickable((By.ID, aba_id)))
            driver.execute_script("arguments[0].click();", aba)
            wait.until(lambda d: d.find_element(By.ID, "tipos").is_enabled())
        except Exception as e:
            print(f"  ⚠ Não foi possível clicar na aba '{aba_id}': {e}")

        # Preenche filtros usando os ids reais do site
        selecionar_filtro(driver, wait, "negocios", TIPO_OPERACAO, obrigatorio=False)
        selecionar_filtro(driver, wait, "tipos", TIPO_IMOVEL)
        selecionar_filtro(driver, wait, "estados", ESTADO)
        aguardar_combo_dependente(driver, wait, "cidades")
        selecionar_filtro(driver, wait, "cidades", CIDADE)
        aguardar_combo_dependente(driver, wait, "bairros")
        selecionar_filtro(driver, wait, "bairros", BAIRRO)

        # Clica em Pesquisar
        botao = wait.until(EC.element_to_be_clickable((By.ID, "botaoDeBusca")))
        botao.click()
        time.sleep(3)

        # ── Coleta página por página ──────────────────────────
        pagina = 1
        while True:
            print(f"\n📄 Página {pagina}...")

            wait.until(EC.presence_of_element_located((By.ID, "resultadoDaBuscaDeImoveis")))
            time.sleep(2)

            cards = driver.find_elements(
                By.XPATH,
                "//div[@id='resultadoDaBuscaDeImoveis']//a[contains(@href, '/imovel/')]",
            )
            print(f"   {len(cards)} cards encontrados")

            for card in cards:
                total_vistos += 1
                dado = {}

                # URL única do anúncio — identificador principal
                try:
                    dado["url_anuncio"] = card.get_attribute("href") or ""
                except:
                    dado["url_anuncio"] = ""

                # Endereço — tenta vários seletores
                endereco = ""
                for seletor in ["ellipse-text", "card-title", "titulo-imovel"]:
                    try:
                        endereco = card.find_element(By.CLASS_NAME, seletor).text.strip()
                        if endereco:
                            break
                    except:
                        continue
                if not endereco:
                    try:
                        endereco = card.find_element(By.XPATH, ".//h2 | .//h3 | .//p[@class]").text.strip()
                    except:
                        endereco = f"{BAIRRO} - {CIDADE}, DF"
                dado["endereco"] = endereco

                # Preço — tenta vários seletores e filtra valor coerente
                preco = None
                for seletor in ["body-large", "preco", "valor", "price"]:
                    try:
                        txt = card.find_element(By.CLASS_NAME, seletor).text.strip()
                        if txt:
                            preco = extrair_numero(txt)
                            if preco and preco > 0:
                                break
                    except:
                        continue
                # Sanidade: aluguel acima de 80k provavelmente é venda misturada
                if preco and TIPO_OPERACAO == "ALUGUEL" and preco > 80000:
                    preco = None
                dado["preco"] = preco

                # Quartos
                try:
                    qt = card.find_element(
                        By.XPATH,
                        ".//div[contains(text(),'Quarto') and contains(@class,'rounded-pill')]"
                    ).text
                    dado["quartos"] = int(extrair_numero(qt) or 0) or None
                except:
                    dado["quartos"] = None

                # Metragem
                try:
                    m2 = card.find_element(
                        By.XPATH,
                        ".//div[contains(text(),'m²')]"
                    ).text
                    dado["tamanho_m2"] = extrair_numero(m2)
                except:
                    dado["tamanho_m2"] = None

                # Vagas
                try:
                    vg = card.find_element(
                        By.XPATH,
                        ".//div[contains(@class,'rounded-pill') and (contains(text(),'Vaga') or contains(text(),'Vagas'))]"
                    ).text
                    dado["vagas"] = int(extrair_numero(vg) or 0) or None
                except:
                    dado["vagas"] = None

                dado["suites"] = None

                # Debug — mostra o que foi lido
                print(f"  → {dado['endereco'][:50]} | R$ {dado['preco']} | {dado['quartos']}q | {dado['tamanho_m2']}m²")

                # Salva no banco
                nome_imobiliaria = extrair_imobiliaria(card)
                imob = garantir_imobiliaria(db, nome_imobiliaria)
                ok = salvar_imovel(db, dado, tipo_op.id, tipo_im.id, imob.id)
                if ok:
                    total_salvos += 1

            # Próxima página
            try:
                proximo = driver.find_element(By.CSS_SELECTOR, "span.btn.next")
                if "disabled" in proximo.get_attribute("class"):
                    print("\n✅ Última página atingida.")
                    break
                driver.execute_script("arguments[0].click();", proximo)
                pagina += 1
                time.sleep(2)
            except:
                print("\n✅ Sem botão de próxima página — fim.")
                break

    finally:
        driver.quit()
        db.close()
        print(f"\n{'='*50}")
        print(f"Total visto:  {total_vistos} imóveis")
        print(f"Total salvo:  {total_salvos} imóveis novos no banco")
        print(f"{'='*50}")


# ══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    rodar_scrapper()
