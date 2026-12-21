#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Download de Cartas RPI do INPI (pePI)
=====================================

Fluxo, para cada processo da lista:
  1. Login no pePI (https://busca.inpi.gov.br/pePI/) com a credencial do arquivo .env
  2. Abre a busca de Patente e pesquisa o número do pedido
  3. Entra no processo, confere se é o número certo e vai até "Documentos Publicados" (Cartas RPI)
  4. Clica na carta mais à esquerda (se não houver carta, anota e vai para o próximo)
  5. PAUSA: você resolve o captcha na janela do navegador
     (marcar a caixa, áudio, digitar a resposta, "Verificar")
  6. Assim que o captcha estiver resolvido, o script clica em "Download",
     confere se o arquivo é um PDF válido e salva em ./cartas/

Quando o site se comporta de forma estranha, o robô refaz a busca do MESMO processo:
  - site fora do ar / recusando conexão -> espera voltar (testa a cada 1 min) e continua
  - popup de erro depois do Download ("Erro inesperado", "tente novamente"...)
  - Download que fica carregando e não baixa
  - tela inesperada no meio do caminho, ou abriu outro processo
  - sessão expirada (voltou para a tela de login) -> faz login de novo
  - arquivo baixado que não é PDF
A partir da 2ª tentativa, ele abre uma sessão nova (navegador limpo + login).
Captcha recusado pelo site -> pede para resolver de novo na mesma janela.
No fim, faz uma repescagem dos que falharam; os que ainda falharem vão para pendentes.txt.
Toda falha gera um print da tela e o HTML em ./erros/ (para entender o que aconteceu).

Uso:
  python cartas_inpi.py --configurar            # cadastra/troca o login e a senha
  python cartas_inpi.py processos.txt           # roda a lista
  python cartas_inpi.py pendentes.txt           # roda só os que falharam
  python cartas_inpi.py processos.txt --passo   # pausa antes de cada ação
"""
import argparse
import csv
import datetime
import getpass
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

BASE = "https://busca.inpi.gov.br"
URL_LOGIN = BASE + "/pePI/"
URL_PATENTE = BASE + "/pePI/jsp/patentes/PatenteSearchBasico.jsp"

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
CONGELADO = getattr(sys, "frozen", False)  # rodando como executável (PyInstaller)


def pasta_dados():
    """No executável, tudo fica em Documentos/Cartas INPI (igual no Mac e no Windows).
    Rodando o .py, fica na própria pasta do script."""
    if CONGELADO or os.getenv("CARTAS_INPI_DADOS"):
        p = Path(os.getenv("CARTAS_INPI_DADOS") or (Path.home() / "Documents" / "Cartas INPI"))
        p.mkdir(parents=True, exist_ok=True)
        return p
    return Path(__file__).resolve().parent


PASTA = pasta_dados()
ARQ_ENV = PASTA / ".env"
PASTA_CARTAS = PASTA / "cartas"
PASTA_ERROS = PASTA / "erros"
RELATORIO = PASTA / "relatorio.csv"
PENDENTES = PASTA / "pendentes.txt"
LISTA_PADRAO = PASTA / "processos.txt"
MODELO_LISTA = "# Um processo por linha. Linhas com # são ignoradas. Exemplo:\n# BR 10 2022 022676 8\n"

SEL_LOGIN = "input[name=T_Senha]"
SEL_BUSCA = "input[name=NumPedido]"
SEL_RESULTADO = "a[href*='Action=detail']"
SEL_CARTAS = ".scroll-content-item img.salvaDocumento"
SEL_MODAL = "#janelaModalCaptchaDownload"
SEL_DOWNLOAD = "#janelaModalCaptchaDownload #captchaButton"
SEL_ERRO_CAPTCHA = "#janelaModalCaptchaDownload #msgErroCaptcha"
SEL_CARREGANDO = "#janelaModalCaptchaDownload #loader"
TXT_SEM_RESULTADO = "Nenhum resultado foi encontrado"

MODO_PASSO = False


class Retentar(Exception):
    """Algo saiu do esperado: refazer a busca deste mesmo processo."""


class SessaoPerdida(Retentar):
    """O site voltou para a tela de login."""


def site_fora(e):
    """Erros de rede: o site caiu, recusou a conexão ou a internet caiu."""
    t = str(e)
    return "net::ERR_" in t or "ECONNRESET" in t or "ETIMEDOUT" in t


# ---------------------------------------------------------------------------
# utilidades
# ---------------------------------------------------------------------------
def passo(msg):
    print(f"[{datetime.datetime.now():%H:%M:%S}] {msg}", flush=True)
    if MODO_PASSO:
        input("      ↳ Enter para continuar...")


def destacar(loc):
    """Contorna o elemento em vermelho, para você ver onde o robô vai clicar."""
    try:
        loc.scroll_into_view_if_needed(timeout=5000)
        loc.evaluate("e => { e.style.outline = '3px solid red'; e.style.outlineOffset = '2px'; }")
    except Exception:
        pass


def avisar_som(ligado):
    if not ligado:
        return
    try:
        if IS_MAC:
            subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"])
        elif IS_WIN:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        else:
            print("\a", end="", flush=True)
    except Exception:
        print("\a", end="", flush=True)


def esc_env(v):
    return v.replace("\\", "\\\\").replace('"', '\\"')


def configurar():
    print("Cadastro da credencial do INPI (fica salva só neste computador, no arquivo .env)")
    login = input("Login: ").strip()
    senha = getpass.getpass("Senha (não aparece enquanto digita): ")
    ARQ_ENV.write_text(f'INPI_LOGIN="{esc_env(login)}"\nINPI_SENHA="{esc_env(senha)}"\n', encoding="utf-8")
    try:
        os.chmod(ARQ_ENV, 0o600)  # Mac: só o seu usuário consegue ler (no Windows a pasta já é do usuário)
    except Exception:
        pass
    print(f"Credencial salva em {ARQ_ENV}")


def ler_credencial():
    load_dotenv(ARQ_ENV)
    login, senha = os.getenv("INPI_LOGIN"), os.getenv("INPI_SENHA")
    if not login or not senha:
        print("Ainda não há login cadastrado.\n")
        configurar()
        load_dotenv(ARQ_ENV, override=True)
        login, senha = os.getenv("INPI_LOGIN"), os.getenv("INPI_SENHA")
    return login, senha


def abrir_pasta(caminho):
    try:
        if IS_MAC:
            subprocess.Popen(["open", str(caminho)])
        elif IS_WIN:
            os.startfile(str(caminho))
    except Exception:
        print(caminho)


def abrir_no_editor(caminho):
    try:
        if IS_MAC:
            subprocess.Popen(["open", "-e", str(caminho)])
        elif IS_WIN:
            os.startfile(str(caminho))
    except Exception:
        pass


def preparar_lista(caminho):
    """Garante que a lista exista e tenha processos; se não tiver, abre para editar e espera."""
    caminho = Path(caminho)
    if not caminho.exists():
        caminho.write_text(MODELO_LISTA, encoding="utf-8")
    while not ler_lista(caminho):
        print(f"\nA lista está vazia: {caminho}")
        print("Abri o arquivo: coloque os processos (um por linha), salve e feche.")
        abrir_no_editor(caminho)
        input("Depois de salvar, aperte Enter aqui...")
    return ler_lista(caminho)


def so_digitos_pedido(texto):
    """'BR 10 2022 022676 8 B1' -> '1020220226768' (ignora o código final B1/A2...)."""
    m = re.search(r"BR\s*([\d\s.\-]+)", texto, re.I)
    return re.sub(r"\D", "", m.group(1) if m else texto)


def ler_lista(caminho):
    """Aceita linhas como 'BR 10 2022 022676 8', 'BR1020220226768' ou só os dígitos."""
    numeros = []
    for linha in Path(caminho).read_text(encoding="utf-8", errors="ignore").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        d = so_digitos_pedido(linha)
        if d and d not in numeros:
            numeros.append(d)
    return numeros


CABECALHO = ["data_hora", "processo", "status", "tentativas", "motivo", "arquivo"]


def registrar(numero, status, tentativas, motivo="", arquivo=""):
    if RELATORIO.exists():
        with open(RELATORIO, encoding="utf-8") as f:
            if f.readline().strip() != ";".join(CABECALHO):   # relatório de versão antiga
                f.close()
                RELATORIO.rename(RELATORIO.with_name("relatorio_antigo.csv"))
    novo = not RELATORIO.exists()
    with open(RELATORIO, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if novo:
            w.writerow(CABECALHO)
        w.writerow([f"{datetime.datetime.now():%d/%m/%Y %H:%M:%S}", f"BR {numero}",
                    status, tentativas, motivo, arquivo])


# ---------------------------------------------------------------------------
# robô
# ---------------------------------------------------------------------------
class Robo:
    def __init__(self, pw, args, login, senha):
        self.args = args
        self.login, self.senha = login, senha
        self.nav = None
        erros = []
        for canal in (["chrome", "msedge"] if IS_WIN else ["chrome"]):
            try:
                self.nav = pw.chromium.launch(channel=canal, headless=False, slow_mo=args.lento,
                                              args=["--start-maximized"])
                break
            except Exception as e:
                erros.append(f"{canal}: {str(e).splitlines()[0][:120]}")
        if self.nav is None:
            raise RuntimeError("Não encontrei o Google Chrome" + (" nem o Microsoft Edge" if IS_WIN else "")
                               + ". Instale o Chrome e abra de novo.\n  " + "\n  ".join(erros))
        self.ctx = None
        self.pg = None

    # ---- sessão ----------------------------------------------------------
    def nova_sessao(self):
        """Navegador limpo (sem cookies) + login."""
        if self.ctx:
            try:
                self.ctx.close()
            except Exception:
                pass
        self.ctx = self.nav.new_context(accept_downloads=True, no_viewport=True)
        self.pg = self.ctx.new_page()
        self.pg.set_default_timeout(30000)
        self.ctx.on("page", lambda nova: nova.close())  # abas extras (ex.: avaliação) são fechadas
        self.alertas, self.downloads, self.pdfs = [], [], []
        self.pg.on("dialog", self._on_dialog)
        self.pg.on("download", lambda d: self.downloads.append(d))
        self.pg.on("response", self._on_response)
        self.fazer_login()

    def respirar(self, fator=1.0):
        """Pausa variável entre ações, para o ritmo não ser de rajada."""
        a, b = self.args.acao_min, self.args.acao_max
        try:
            self.pg.wait_for_timeout(random.uniform(a, b) * 1000 * fator)
        except Exception:
            time.sleep(random.uniform(a, b) * fator)

    def esperar_site(self):
        """Testa o site a cada minuto até ele responder (ou até o limite)."""
        limite = self.args.espera_site_min
        passo(f"O site do INPI não está respondendo (fora do ar ou bloqueio temporário). "
              f"Vou testar de vez em quando, até {limite} min")
        avisar_som(not self.args.sem_som)
        # checagens cada vez mais espaçadas (2, 4, 8, 10, 10... min): insistir pode prolongar um bloqueio
        esperado, intervalo = 0, 2
        while esperado < limite:
            espera = min(intervalo, limite - esperado)
            print(f"      … próxima checagem em {espera} min", flush=True)
            time.sleep(espera * 60)
            esperado += espera
            intervalo = min(intervalo * 2, 10)
            try:
                ctx = self.nav.new_context()
                r = ctx.request.get(URL_LOGIN, timeout=30000)
                ctx.close()
                if r.ok:
                    passo(f"O site voltou ✔ (depois de {esperado} min)")
                    return True
            except Exception:
                pass
        passo("O site continua fora do ar")
        return False

    def iniciar(self):
        """Primeira sessão, com novas tentativas se o site estiver instável."""
        for t in range(1, 4):
            try:
                self.nova_sessao()
                return
            except Exception as e:
                if "Login não aceito" in str(e):
                    raise
                passo(f"Não consegui abrir o pePI ({str(e).splitlines()[0][:100]})")
                if t == 3 or not self.esperar_site():
                    raise RuntimeError("O site do INPI está fora do ar. Tente mais tarde.")

    def _on_dialog(self, d):
        print(f"      ⚠ popup do site: {d.message}", flush=True)
        self.alertas.append(d.message)
        try:
            d.accept()
        except Exception:
            pass

    def _on_response(self, r):
        # caso o site abra o PDF na própria página em vez de baixar
        try:
            if "PdfController" in r.url and "pdf" in r.headers.get("content-type", "").lower():
                self.pdfs.append(r)
        except Exception:
            pass

    def fazer_login(self):
        pg = self.pg
        passo("Abrindo o pePI")
        pg.goto(URL_LOGIN, timeout=60000)
        passo("Preenchendo login e senha")
        destacar(pg.locator("input[name=T_Login]"))
        pg.fill("input[name=T_Login]", self.login)
        pg.fill(SEL_LOGIN, self.senha)
        botao = pg.locator("form[name=F_LoginCliente] input[type=submit]")
        destacar(botao)
        passo("Clicando em Continuar (login)")
        botao.click()
        pg.wait_for_load_state()
        if pg.locator(SEL_LOGIN).count() > 0:
            raise RuntimeError("Login não aceito. Confira a credencial com --configurar.")
        passo("Login feito ✔")

    # ---- verificações ----------------------------------------------------
    def no_login(self):
        try:
            return self.pg.locator(SEL_LOGIN).count() > 0
        except Exception:
            return False

    def esperar(self, condicoes, timeout_s, descricao):
        """Espera a primeira condição verdadeira. condicoes = {nome: função}.
        Usa pg.wait_for_timeout (e não time.sleep) para os eventos do site continuarem chegando."""
        fim = time.time() + timeout_s
        while time.time() < fim:
            if self.no_login():
                raise SessaoPerdida("a sessão expirou (voltou para o login)")
            for nome, cond in condicoes.items():
                try:
                    if cond():
                        return nome
                except Exception:
                    pass
            self.pg.wait_for_timeout(400)
        raise Retentar(f"tela inesperada: esperava {descricao}")

    def evidencia(self, numero, motivo):
        """Salva print + HTML da tela do erro em ./erros/."""
        try:
            PASTA_ERROS.mkdir(exist_ok=True)
            base = PASTA_ERROS / f"{datetime.datetime.now():%Y%m%d_%H%M%S}_BR{numero}"
            self.pg.screenshot(path=f"{base}.png", full_page=True)
            Path(f"{base}.html").write_text(self.pg.content(), encoding="utf-8")
            Path(f"{base}.txt").write_text(f"{motivo}\nURL: {self.pg.url}\n", encoding="utf-8")
            return base.name
        except Exception:
            return ""

    # ---- um processo -----------------------------------------------------
    def baixar_carta(self, numero):
        pg = self.pg

        # 1) busca de Patente
        passo(f"BR {numero}: abrindo a busca de Patente")
        pg.goto(URL_PATENTE, timeout=60000)
        self.esperar({"busca": lambda: pg.locator(SEL_BUSCA).count() > 0}, 30, "o formulário de busca")
        campo = pg.locator(SEL_BUSCA)
        self.respirar()
        destacar(campo)
        passo(f"BR {numero}: digitando o número do pedido")
        campo.fill(numero)
        botao = pg.locator("input[name=botao]")
        self.respirar(0.5)
        destacar(botao)
        passo(f"BR {numero}: pesquisando")
        botao.click()

        r = self.esperar({
            "achou": lambda: pg.locator(SEL_RESULTADO).count() > 0,
            "nada": lambda: pg.get_by_text(TXT_SEM_RESULTADO).count() > 0,
        }, 45, "o resultado da pesquisa")
        if r == "nada":
            passo(f"BR {numero}: o site informou que não há resultado")
            return "nao encontrado", ""

        # 2) entra no processo (e confere se é o número certo)
        link = pg.locator(SEL_RESULTADO).first
        if so_digitos_pedido(link.inner_text()) != numero:
            raise Retentar(f"a pesquisa trouxe outro processo ({link.inner_text().strip()})")
        self.respirar()
        destacar(link)
        passo(f"BR {numero}: entrando no processo")
        link.click()
        self.esperar({"detalhe": lambda: "Dados atualizados" in pg.inner_text("body")
                      and re.search(r"N.\s*do\s*Pedido", pg.inner_text("body"))},
                     60, "a página do processo")
        m = re.search(r"N.\s*do\s*Pedido:\s*(BR[^\n]+)", pg.inner_text("body"))
        if not m or so_digitos_pedido(m.group(1)) != numero:
            raise Retentar(f"abriu a página de outro processo ({m.group(1).strip() if m else '?'})")
        url_detalhe = pg.url
        self.respirar(1.5)

        # 3) cartas (ordem da página = da esquerda para a direita)
        cartas = pg.locator(SEL_CARTAS)
        qtd = cartas.count()
        if qtd == 0:
            passo(f"BR {numero}: nenhuma carta disponível → próximo processo")
            return "sem carta", ""
        carta = cartas.first
        rotulo = carta.locator("xpath=following-sibling::label").inner_text().strip() or "carta"
        rotulo_arq = re.sub(r"\W+", "", rotulo)
        destino = PASTA_CARTAS / f"BR{numero}_{rotulo_arq}.pdf"

        self.respirar()
        destacar(carta)
        passo(f"BR {numero}: {qtd} carta(s); clicando na mais à esquerda ({rotulo})")
        carta.click()
        modal = pg.locator(SEL_MODAL)
        self.esperar({"modal": lambda: modal.is_visible()}, 20, "a janela do captcha")

        # 4) captcha (você resolve) + 5) download
        token_anterior = ""
        for recusa in range(1, 4):
            token = self._esperar_captcha(numero, modal, url_detalhe, token_anterior, recusa)
            if token in ("fechado", "tempo"):
                return ("captcha fechado" if token == "fechado" else "captcha sem resposta"), ""
            resultado = self._clicar_download(numero, destino)
            if resultado == "captcha recusado":
                token_anterior = token
                passo(f"BR {numero}: o site recusou o captcha → resolva de novo na mesma janela")
                continue
            return "baixado", resultado
        raise Retentar("captcha recusado 3 vezes")

    def _esperar_captcha(self, numero, modal, url_detalhe, token_anterior, vez):
        pg = self.pg
        try:
            pg.bring_to_front()
        except Exception:
            pass
        avisar_som(not self.args.sem_som)
        print("\n" + "=" * 70)
        print(f"  ⏸  BR {numero} — RESOLVA O CAPTCHA NA JANELA DO NAVEGADOR"
              + (f"  (de novo: {vez}ª vez)" if vez > 1 else ""))
        print("     (marque a caixa, escolha o áudio, digite a resposta e clique em Verificar)")
        print("     O robô continua sozinho quando o captcha estiver resolvido.")
        print("=" * 70 + "\n", flush=True)
        fim = time.time() + self.args.captcha_min * 60
        while time.time() < fim:
            if self.no_login():
                raise SessaoPerdida("a sessão expirou durante o captcha")
            try:
                token = pg.evaluate(
                    "() => (window.grecaptcha && grecaptcha.getResponse) ? grecaptcha.getResponse() : ''")
            except Exception:
                token = ""
            if token and token != token_anterior:
                return token
            if not modal.is_visible():
                if pg.url == url_detalhe:
                    passo(f"BR {numero}: você fechou a janela do captcha → pulando este processo")
                    return "fechado"
                raise Retentar("a página mudou sozinha durante o captcha")
            pg.wait_for_timeout(700)
        passo(f"BR {numero}: tempo do captcha esgotado → pulando")
        return "tempo"

    def _clicar_download(self, numero, destino):
        """Clica em Download e devolve o nome do arquivo salvo ou 'captcha recusado'.
        Levanta Retentar para popup de erro, carregamento infinito, tela inesperada ou arquivo inválido."""
        pg = self.pg
        self.alertas.clear()
        self.downloads.clear()
        self.pdfs.clear()
        botao = pg.locator(SEL_DOWNLOAD)
        destacar(botao)
        passo(f"BR {numero}: captcha resolvido ✔ clicando em Download")
        botao.click()

        limite = self.args.download_seg
        inicio = time.time()
        while True:
            if self.downloads or self.pdfs:
                break
            if self.alertas:
                raise Retentar(f"popup de erro do site: {self.alertas[-1]}")
            if self.no_login():
                raise SessaoPerdida("a sessão expirou ao clicar em Download")
            try:
                erro = pg.locator(SEL_ERRO_CAPTCHA)
                if erro.count() and erro.first.is_visible() and erro.first.inner_text().strip():
                    msg = erro.first.inner_text().strip()
                    print(f"      ⚠ mensagem do site: {msg}")
                    if "captcha" in msg.lower() or "verifica" in msg.lower():
                        return "captcha recusado"
                    raise Retentar(f"erro na janela de download: {msg}")
            except Retentar:
                raise
            except Exception:
                pass
            decorrido = time.time() - inicio
            if decorrido > limite:
                carregando = False
                try:
                    carregando = pg.locator(SEL_CARREGANDO).first.is_visible()
                except Exception:
                    pass
                raise Retentar("o Download ficou carregando e não baixou" if carregando
                               else "o Download não começou (nenhum arquivo em "
                                    f"{limite}s)")
            pg.wait_for_timeout(500)

        PASTA_CARTAS.mkdir(exist_ok=True)
        tmp = destino.with_suffix(".parcial")
        if self.downloads:
            d = self.downloads[0]
            falha = d.failure()  # espera o download terminar
            if falha:
                raise Retentar(f"o download foi interrompido ({falha})")
            d.save_as(tmp)
        else:
            tmp.write_bytes(self.pdfs[0].body())

        dados = tmp.read_bytes()[:5]
        tamanho = tmp.stat().st_size
        if not dados.startswith(b"%PDF") or tamanho < 1000:
            tmp.unlink(missing_ok=True)
            raise Retentar(f"o arquivo baixado não é um PDF válido ({tamanho} bytes)")
        tmp.replace(destino)
        passo(f"BR {numero}: salvo em cartas/{destino.name} ✔ ({tamanho // 1024} KB)")
        return destino.name

    # ---- com novas tentativas -------------------------------------------
    def processar(self, numero):
        """Tenta até N vezes, sempre refazendo a busca deste processo.
        Devolve (status, tentativas, motivo, arquivo)."""
        n = self.args.tentativas
        motivo = ""
        for t in range(1, n + 1):
            try:
                if t > 1:
                    print(f"\n      ↻ BR {numero}: tentativa {t} de {n} (refazendo a busca)")
                status, arq = self.baixar_carta(numero)
                return status, t, "", arq
            except SessaoPerdida as e:
                motivo = str(e)
                passo(f"BR {numero}: {motivo} → fazendo login de novo")
                self.evidencia(numero, motivo)
                self._recomecar(nova_sessao=True)
            except (Retentar, PWTimeout, Exception) as e:
                motivo = str(e).splitlines()[0][:150] if str(e) else type(e).__name__
                if isinstance(e, PWTimeout):
                    motivo = "o site demorou demais para responder"
                arq_erro = self.evidencia(numero, motivo)
                passo(f"BR {numero}: ✖ {motivo}" + (f"  [print: erros/{arq_erro}.png]" if arq_erro else ""))
                if site_fora(e):
                    motivo = "site do INPI fora do ar"
                    if not self.esperar_site():
                        return "falhou", t, motivo, ""
                    self._recomecar(nova_sessao=True)
                    continue
                if t < n:
                    espera = [5, 15, 30, 60][min(t - 1, 3)]
                    passo(f"BR {numero}: aguardando {espera}s antes de tentar de novo")
                    time.sleep(espera)
                    # 1ª falha: só refaz a busca na mesma sessão;
                    # 2ª falha: aí sim navegador limpo + login (para estados estranhos presos na sessão)
                    self._recomecar(nova_sessao=(t >= 2))
        return "falhou", n, motivo, ""

    def _recomecar(self, nova_sessao):
        try:
            if nova_sessao:
                passo("Abrindo uma sessão nova (navegador limpo + login)")
                self.nova_sessao()
        except Exception as e:
            passo(f"Não consegui reabrir a sessão ({str(e).splitlines()[0][:100]}); tento na próxima")

    def fechar(self):
        try:
            self.nav.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
def intervalo_bloco(robo, feitos):
    """A cada N processos, uma pausa maior (como alguém que para um pouco)."""
    a = robo.args
    if a.bloco <= 0 or feitos == 0 or feitos % a.bloco:
        return
    minutos = random.uniform(a.intervalo_min, a.intervalo_max)
    passo(f"☕ Intervalo de {minutos:.1f} min após {feitos} processos (evita acessos em sequência)")
    fim = time.time() + minutos * 60
    while time.time() < fim:
        resta = int(fim - time.time())
        print(f"\r      retomando em {resta // 60:02d}:{resta % 60:02d} ", end="", flush=True)
        time.sleep(1)
    print()


def rodar_lista(robo, numeros, rodada):
    resumo, falhas = {}, []
    acessados = 0
    for i, numero in enumerate(numeros, 1):
        print(f"\n----- {rodada} [{i}/{len(numeros)}] BR {numero} -----")
        if not robo.args.rebaixar and list(PASTA_CARTAS.glob(f"BR{numero}_*.pdf")):
            passo(f"BR {numero}: já baixado antes → pulando")
            status, t, motivo, arq = "ja existia", 0, "", ""
        else:
            intervalo_bloco(robo, acessados)
            status, t, motivo, arq = robo.processar(numero)
            acessados += 1
            # pausa curta e variável entre processos: evita sobrecarregar o site
            try:
                robo.pg.wait_for_timeout(random.randint(robo.args.pausa_min * 1000,
                                                        robo.args.pausa_max * 1000))
            except Exception:
                time.sleep(3)
        registrar(numero, status, t, motivo, arq)
        resumo[status] = resumo.get(status, 0) + 1
        if status in ("falhou", "captcha sem resposta"):
            falhas.append((numero, motivo or status))
    return resumo, falhas


def main():
    global MODO_PASSO
    ap = argparse.ArgumentParser(description="Baixa as Cartas RPI do INPI (pePI).")
    ap.add_argument("lista", nargs="?", default=str(LISTA_PADRAO),
                    help="arquivo .txt com um processo por linha (padrão: processos.txt)")
    ap.add_argument("--configurar", action="store_true", help="cadastra ou troca login e senha")
    ap.add_argument("--pendentes", action="store_true", help="roda só os processos de pendentes.txt")
    ap.add_argument("--abrir-pasta", action="store_true", help="abre a pasta de trabalho e sai")
    ap.add_argument("--verificar", action="store_true",
                    help="testa se o navegador abre (não acessa o INPI) e sai")
    ap.add_argument("--passo", action="store_true", help="pausa antes de cada ação")
    ap.add_argument("--lento", type=int, default=250, help="atraso fixo de cada ação do navegador em ms")
    ap.add_argument("--acao-min", type=float, default=1.0, help="pausa mínima entre ações (s)")
    ap.add_argument("--acao-max", type=float, default=3.0, help="pausa máxima entre ações (s)")
    ap.add_argument("--captcha-min", type=int, default=5, help="minutos para resolver cada captcha")
    ap.add_argument("--tentativas", type=int, default=3, help="tentativas por processo (padrão 3)")
    ap.add_argument("--download-seg", type=int, default=60,
                    help="segundos esperando o download começar (padrão 60)")
    ap.add_argument("--pausa-min", type=int, default=8, help="pausa mínima entre processos (s)")
    ap.add_argument("--pausa-max", type=int, default=20, help="pausa máxima entre processos (s)")
    ap.add_argument("--bloco", type=int, default=15, help="intervalo maior a cada N processos (0 = nunca)")
    ap.add_argument("--intervalo-min", type=float, default=2, help="intervalo mínimo do bloco (min)")
    ap.add_argument("--intervalo-max", type=float, default=4, help="intervalo máximo do bloco (min)")
    ap.add_argument("--espera-site-min", type=int, default=30,
                    help="minutos esperando o site voltar quando ele cai/bloqueia (padrão 30)")
    ap.add_argument("--sem-repescagem", action="store_true", help="não repete os que falharam no fim")
    ap.add_argument("--sem-som", action="store_true", help="não toca som quando precisar do captcha")
    ap.add_argument("--rebaixar", action="store_true", help="baixa de novo mesmo se o PDF já existir")
    a = ap.parse_args()

    if a.configurar:
        configurar()
        return
    if a.verificar:
        verificar_instalacao()
        return
    if a.abrir_pasta:
        abrir_pasta(PASTA)
        return
    if a.pendentes:
        if not PENDENTES.exists():
            print("Não há pendentes.txt: nenhum processo pendente.")
            return
        a.lista = str(PENDENTES)
    MODO_PASSO = a.passo
    login, senha = ler_credencial()

    print(f"Pasta de trabalho: {PASTA}")
    numeros = preparar_lista(a.lista)
    print(f"{len(numeros)} processo(s) na lista {Path(a.lista).name}.\n")

    with sync_playwright() as p:
        robo = Robo(p, a, login, senha)
        try:
            robo.iniciar()
        except RuntimeError as e:
            print(f"\n✖ {e}")
            robo.fechar()
            sys.exit(1)

        resumo, falhas = rodar_lista(robo, numeros, "1ª rodada")

        if falhas and not a.sem_repescagem:
            print(f"\n===== REPESCAGEM: tentando de novo {len(falhas)} processo(s) que falharam =====")
            robo.respirar(3)   # sem novo login: só reabre a sessão se ela tiver caído
            resumo2, falhas = rodar_lista(robo, [n for n, _ in falhas], "repescagem")
            for k, v in resumo2.items():
                chave = f"{k} (repescagem)"
                resumo[chave] = resumo.get(chave, 0) + v

        if falhas:
            PENDENTES.write_text("".join(f"BR {n}\n" for n, _ in falhas), encoding="utf-8")
        elif PENDENTES.exists():
            PENDENTES.unlink()

        print("\n===== RESUMO =====")
        for k, v in resumo.items():
            print(f"  {k}: {v}")
        if falhas:
            print(f"\n  Ainda pendentes ({len(falhas)}) — salvos em pendentes.txt:")
            for n, motivo in falhas:
                print(f"    BR {n}: {motivo}")
            print("  Para tentar só esses depois, rode o programa com a opção --pendentes")
        print(f"\nPDFs em: {PASTA_CARTAS}\nRelatório: {RELATORIO}\nPrints de erro: {PASTA_ERROS}")
        input("\nEnter para fechar o navegador...")
        robo.fechar()


def verificar_instalacao():
    print(f"Sistema: {sys.platform} | executável: {'sim' if CONGELADO else 'não'}")
    print(f"Pasta de trabalho: {PASTA}")
    with sync_playwright() as p:
        for canal in (["chrome", "msedge"] if IS_WIN else ["chrome"]):
            try:
                nav = p.chromium.launch(channel=canal, headless=True)
                pg = nav.new_page()
                pg.set_content("<p id=ok>ok</p>")
                print(f"Navegador {canal}: OK (versão {nav.version}) ✔")
                nav.close()
                return
            except Exception as e:
                print(f"Navegador {canal}: falhou ({str(e).splitlines()[0][:150]})")
    print("✖ Nenhum navegador funcionou. Instale o Google Chrome.")
    raise SystemExit(1)


def iniciar_programa():
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")  # acentos/símbolos no console do Windows
        except Exception:
            pass
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompido.")
    except SystemExit:
        raise
    except Exception as e:
        print(f"\n✖ Erro: {e}")
        if CONGELADO:
            try:
                input("\nEnter para fechar...")
            except Exception:
                pass
        raise SystemExit(1)


if __name__ == "__main__":
    iniciar_programa()
