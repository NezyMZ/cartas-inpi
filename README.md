# Cartas INPI

Baixa as **Cartas RPI** de processos de patente no pePI do INPI
(https://busca.inpi.gov.br/pePI/). Funciona no **Windows** e no **Mac**.

O robô abre o Google Chrome numa janela visível, faz login com a sua credencial e,
para cada processo da lista, baixa a carta mais à esquerda em "Documentos Publicados".
**O captcha é sempre resolvido por você.** O robô pausa e continua sozinho depois.

## Instalação (sem Python)

| Sistema | Arquivo | Precisa de |
|---|---|---|
| Windows 10/11 | `CartasINPI-Windows.exe` | Google Chrome ou Microsoft Edge (o Edge já vem no Windows) |
| Mac Intel | `CartasINPI` (gerado com `build_mac.sh`) | Google Chrome |
| Mac Apple Silicon (M1/M2/M3...) | `CartasINPI-Mac-AppleSilicon` | Google Chrome |

Os executáveis ficam na aba **Releases** do repositório (ou em **Actions → artefatos**).

1. Baixe o arquivo do seu sistema e coloque onde quiser (ex.: na Área de Trabalho).
2. **Windows:** dois cliques. Se aparecer "O Windows protegeu o computador", clique em
   **Mais informações → Executar assim mesmo** (o programa não é assinado digitalmente).
3. **Mac:** clique com o botão direito → **Abrir** → **Abrir** (só na primeira vez).
   Se o macOS disser que o arquivo está danificado ou não abrir, rode no Terminal:
   `xattr -d com.apple.quarantine ~/Downloads/CartasINPI*` e depois `chmod +x` no arquivo.

## Primeira vez
O programa cria a pasta de trabalho **Documentos/Cartas INPI**, pede seu **login e
senha do INPI** (salvos só no seu computador, no arquivo `.env` dessa pasta) e abre
o **`processos.txt`** para você colocar os processos.

## Uso diário
1. Coloque os processos em **Documentos/Cartas INPI/processos.txt**, um por linha:
   ```
   BR 10 2022 022676 8
   BR1020220226768
   ```
2. Abra o **CartasINPI**.
3. Quando aparecer **"RESOLVA O CAPTCHA"** (com um som), resolva na janela do navegador.
   Você tem 5 minutos por captcha.

## Resultado (em Documentos/Cartas INPI)
- **`cartas/`**: PDFs, com nomes como `BR1020220226768_RPI2785.pdf`
- **`relatorio.csv`** (abre no Excel): status, tentativas e motivo de cada processo
- **`pendentes.txt`**: os que falharam (rode com `--pendentes` para tentar só eles)
- **`erros/`**: print + HTML de cada falha
- Processos que já têm PDF são pulados se você rodar de novo.

## Como o processo funciona (o que você vai ver na tela)

| # | O robô faz | Onde no site |
|---|---|---|
| 1 | Abre o pePI, preenche **login e senha** e clica em **Continuar** | busca.inpi.gov.br/pePI |
| 2 | Abre a busca de **Patente** | Pesquisa Básica |
| 3 | Digita o **número do pedido** e clica em **pesquisar** | campo "Contenha o Número do Pedido" |
| 4 | Clica no processo encontrado | lista de resultados |
| 5 | Desce até **Documentos Publicados** (as Cartas RPI) | final da página do processo |
| 6 | Sem carta: anota "sem carta" e vai para o próximo processo | |
| 7 | Com carta: clica na **mais à esquerda** e abre a janela do captcha | |
| 8 | **⏸ Pausa: você resolve o captcha** (caixa, áudio, resposta, **Verificar**) | janela do captcha |
| 9 | Percebe que o captcha foi resolvido, clica em **Download** e salva o PDF | |

O elemento em que o robô vai clicar fica **contornado em vermelho**, e a janela
do programa narra cada passo.

## Quando o site se comporta de forma estranha
O robô **refaz a busca do mesmo processo** (não recomeça a lista) quando:

| Situação | O que o robô faz |
|---|---|
| Popup de erro depois do Download ("Erro inesperado", "tente novamente") | Fecha o popup e refaz a busca |
| Download fica carregando e não baixa (60 s) | Refaz a busca |
| Tela inesperada no meio do caminho | Refaz a busca |
| A pesquisa ou a página aberta é de **outro** processo | Refaz a busca (evita baixar a carta errada) |
| Voltou para a tela de login (sessão expirou) | Faz login de novo e refaz a busca |
| O arquivo baixado não é um PDF de verdade | Apaga e refaz a busca |
| O site recusou o captcha | Pede para você resolver de novo na mesma janela |
| O site caiu ou bloqueou o acesso | Espera ele voltar (checa após 2, 4, 8, 10... min, até 30 min) |

- Até **3 tentativas** por processo. A 2ª usa a mesma sessão. Só a 3ª abre uma
  **sessão nova** (navegador limpo + login), que costuma resolver estados estranhos do site.
- Entre as tentativas, ele espera 5 s, depois 15 s.
- No fim da lista, faz uma **repescagem** dos que falharam. Os que ainda falharem
  vão para **`pendentes.txt`**. Para rodar só esses: `.venv/bin/python cartas_inpi.py pendentes.txt`.
- Cada falha gera **print da tela + HTML** em `erros/`. Se aparecer uma tela nova
  e estranha, é só me mandar o print.
- Quando precisar de você no captcha, o Mac **toca um som** e traz o Chrome para a frente.

## Ritmo (para não ser bloqueado)
O site do INPI pode **bloquear por um tempo** quem faz muitos acessos seguidos.
Por isso o robô trabalha num ritmo calmo:

| Onde | Pausa (sorteada a cada vez) |
|---|---|
| Entre as ações de um processo (digitar, pesquisar, abrir, clicar) | 1 a 3 s |
| Depois de abrir a página do processo | 1,5 a 4,5 s |
| Entre um processo e outro | 8 a 20 s |
| A cada 15 processos | intervalo de 2 a 4 min |

- **Login uma vez só.** Entre processos, ele apenas volta para a busca. Só faz login
  de novo se o site derrubar a sessão, na 3ª tentativa de um processo com erro, ou
  quando o site volta depois de cair.
- Contando o tempo do captcha, cada processo leva cerca de 1 minuto, o que dá umas 40 a 50 cartas por hora.
- **Não rode duas cópias ao mesmo tempo** e não diminua muito as pausas.
- Se o site bloquear mesmo assim, o robô espera (até 30 min). Se você precisar continuar
  antes, usar a internet do celular (roteador 4G) funciona.

Ajustes: `--pausa-min 10 --pausa-max 30` (entre processos), `--acao-min 1 --acao-max 3`,
`--bloco 10 --intervalo-min 3 --intervalo-max 6`, `--tentativas 5`, `--download-seg 90`,
`--espera-site-min 60`, `--sem-som`, `--sem-repescagem`.

## Opções (linha de comando)
No Windows, abra o Prompt na pasta do `.exe`; no Mac, o Terminal:

```
CartasINPI --configurar     # trocar login e senha
CartasINPI --pendentes      # rodar só os que falharam
CartasINPI --passo          # para antes de cada ação (para entender o processo)
CartasINPI --abrir-pasta    # abre a pasta Documentos/Cartas INPI
CartasINPI --verificar      # testa se o navegador abre (não acessa o INPI)
CartasINPI --help           # todas as opções
```

## Para desenvolvedores

Rodar pelo código (Python 3.10–3.13):
```
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python cartas_inpi.py                # usa processos.txt desta pasta
```
No Mac também dá para usar `iniciar.command` / `trocar_login.command`.
Rodando pelo código, os dados ficam na pasta do projeto. No executável, ficam em
Documentos/Cartas INPI. Para escolher outra pasta, use a variável `CARTAS_INPI_DADOS`.

Gerar os executáveis:
- **Automático (GitHub Actions):** cada push na `main` gera o `.exe` do Windows e o binário
  do Mac Apple Silicon (aba Actions → artefatos). Uma tag `v1.0.0` cria um Release com os arquivos.
- **Mac (Intel ou Apple Silicon), localmente:** `./build_mac.sh` → `dist/CartasINPI`
- **Windows, localmente:** `build_windows.bat` → `dist\CartasINPI.exe`

O PyInstaller gera o executável só para o sistema em que roda, por isso o do Windows
precisa ser gerado no Windows (ou pelo GitHub Actions).

> O navegador usado é o Chrome/Edge já instalado no computador (o Playwright não traz um
> navegador próprio nos executáveis).
