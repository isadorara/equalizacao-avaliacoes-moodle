# Equalização de Avaliações no Moodle

**Balanceamento da dificuldade de provas individualizadas sorteadas de um banco de questões, com extração de dados e geração de gráficos para comparar as provas antes e depois do balanceamento.**

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Moodle](https://img.shields.io/badge/Moodle-5.0.1-F98012?logo=moodle&logoColor=white)
![MariaDB](https://img.shields.io/badge/MariaDB-10.11-003545?logo=mariadb&logoColor=white)
![Status](https://img.shields.io/badge/status-TCC%20conclu%C3%ADdo-success)
![License](https://img.shields.io/badge/license-MIT-blue)

Código-fonte do Trabalho de Conclusão de Curso **"Comparabilidade entre provas individualizadas baseadas em banco de questões: uma análise psicométrica aplicada à Avaliação Interdisciplinar"**, apresentado ao curso de Ciência da Computação da Pontifícia Universidade Católica de Goiás (PUC Goiás) em 2026.

## Sumário

- [Sobre o projeto](#sobre-o-projeto)
- [Arquitetura](#arquitetura)
- [Como o algoritmo funciona](#como-o-algoritmo-funciona)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Como reproduzir o experimento](#como-reproduzir-o-experimento)
- [Dados utilizados](#dados-utilizados)

---

## Sobre o projeto

Ambientes virtuais como o Moodle permitem sortear questões diferentes para cada estudante a partir de um banco, o que reduz a repetição de enunciados. O efeito colateral é que cada questão tem sua própria dificuldade, então o sorteio puro gera uma prova com exigência diferente para cada aluno, e dois estudantes com o mesmo domínio do conteúdo podem tirar notas desiguais apenas pelo acaso da seleção. Esse é o cenário da **Avaliação Interdisciplinar (AI)** da PUC Goiás, aplicada todo semestre no Moodle: só em Ciência da Computação, cerca de 800 estudantes fazem a prova a cada semestre, e a nota vale 10% da N2 de cada disciplina do período. As técnicas clássicas de equiparação e de montagem automatizada de testes assumem que os itens já foram calibrados, o que não acontece em bancos formados por questões autorais de professores.

O objetivo do projeto é **desenvolver e avaliar, por simulação, uma estratégia de balanceamento da dificuldade dessas provas que dispense calibração prévia**, estimando a dificuldade dos itens a partir do histórico de respostas que o próprio Moodle já registra. DeposPara testar a ideia de forma controlada e reproduzível, o repositório traz um ambiente Moodle + MariaDB em Docker com uma avaliação análoga à AI, um banco de 62 questões, um simulador de 800 respondentes sintéticos, o serviço de balanceamento e os scripts de análise estatística e geração de figuras.

O balanceador resolveu o problema. Com os mesmos 800 respondentes e o mesmo banco, comparando o sorteio nativo do Moodle com a montagem balanceada:

- a **amplitude da dificuldade média das provas caiu cerca de 73%**, de um intervalo de −0,93 a +0,62 logits para −0,21 a +0,21 logits;
- a **amplitude da nota esperada para um estudante de proficiência mediana caiu cerca de 72%**, de 0,36–0,69 para 0,45–0,54, com desvio-padrão de apenas 0,02 em torno de 0,50;
- a **discriminação foi preservada**: a correlação entre proficiência e nota observada ficou em r = 0,80;
- os **itens não foram distorcidos**: a correlação entre dificuldade e taxa de acerto foi de r = −0,96.

## Arquitetura

```mermaid
flowchart LR
    OP(["Pesquisador"])

    subgraph SIM["Simulação de respondentes"]
        S["simular_respondentes.py"]
    end

    subgraph BAL["Serviço de balanceamento"]
        B["balanceador_quiz.py<br/>polling a cada 0,1 s"]
        CAL["Calibração empírica<br/>(Rasch)"]
        SEL["Seleção balanceada<br/>(sorteio ponderado + Hill Climbing)"]
        B --> CAL
        B --> SEL
    end

    subgraph MOODLE["Infraestrutura (Docker)"]
        WS["Moodle<br/>web services REST"]
        DB[("MariaDB")]
        WS --- DB
    end

    subgraph ENT["Entradas"]
        BQ["banco_questoes.csv<br/>respondentes.csv"]
    end

    subgraph ANA["Análise e figuras"]
        X["extrair_dados.py"]
        G["gerar_graficos.py"]
        CCI["curva_cci.py"]
    end

    OP -->|"executa o cenário"| S
    OP -->|"executa o balanceador"| B

    BQ -->|"itens e proficiências θ"| S
    S -->|"abre e envia tentativas"| WS
    S -->|"mapeia slot → questionid"| DB
    S -->|"registra respostas"| R["respostas_simuladas.csv"]

    B -->|"lê histórico, sonda tentativas<br/>e reescreve questões"| DB
    B -->|"grava dificuldades"| J["calibracao_questoes.json"]

    R --> X
    X --> T["analise_tentativas.csv<br/>analise_questoes.csv"]
    T --> G
    G --> F["Figuras PNG/PDF"]
    CCI --> F2["fig_cci.pdf"]
```

O simulador e o balanceador **não se comunicam diretamente**: o simulador abre uma tentativa pela API REST, o balanceador a detecta no banco por *polling* e substitui as questões sorteadas antes de o respondente simulado responder. Essa arquitetura foi escolhida para validar o método sem alterar o Moodle, e a monografia discute por que ela não é recomendada em produção (condições de corrida).

## Como o algoritmo funciona

O balanceador começa estimando a dificuldade de cada questão a partir do histórico do próprio Moodle: ele consulta o banco de dados, conta quantas vezes cada item foi aplicado e quantas vezes foi acertado, aplica uma suavização para evitar valores extremos em itens pouco usados e converte a proporção de acertos para a escala de logits do modelo de Rasch. Assim, não é preciso calibrar o banco antes da primeira prova, e as estimativas melhoram à medida que mais tentativas são registradas.

Em seguida, cada prova é montada por sorteio estratificado, respeitando a estrutura da AI (4 questões do Enade, 2 de Algoritmos, 2 de Redes e 2 de Banco de Dados). Dentro de cada categoria, os itens menos usados têm mais chance de ser sorteados, o que distribui a exposição do banco ao longo das aplicações.

Por fim, se a dificuldade média da prova candidata se afasta do alvo (zero logits) além de uma tolerância de 0,02, o algoritmo refina a seleção por busca local (*Hill Climbing*): testa trocas de itens dentro da mesma categoria, mantém a que mais reduz o desvio e repete por até 250 iterações. Como as trocas nunca atravessam categorias, a composição por disciplina e a ordem dos blocos permanecem inalteradas. Os detalhes matemáticos estão na monografia.

## Estrutura do repositório

```
equalizacao-avaliacoes-moodle/
├── dados/
│   ├── entrada/
│   │   ├── banco_questoes.csv         # 62 itens: tópico, id no Moodle, % de acerto, b verdadeiro, gabarito
│   │   ├── respondentes.csv           # 800 respondentes sintéticos: θ e id da tentativa no Moodle
│   │   └── calibracao_questoes.json   # dificuldades empíricas gravadas pelo balanceador
│   └── gerados/
│       ├── baseline/                  # rodada de controle (sorteio nativo do Moodle)
│       │   ├── respostas_simuladas.csv
│       │   ├── analise_tentativas.csv
│       │   └── analise_questoes.csv
│       └── balanceado/                # rodada com o balanceador
│           ├── respostas_simuladas.csv
│           ├── analise_tentativas.csv
│           └── analise_questoes.csv
├── infra/
│   └── docker-compose.yml             # Moodle 5.0.1 + MariaDB 10.11
├── resultados/                        # figuras geradas (PNG e PDF)
├── src/
│   ├── simular_respondentes.py        # automatiza as tentativas via REST e consultas ao MariaDB
│   ├── balanceador_quiz.py            # calibração, seleção balanceada e serviço de polling
│   ├── extrair_dados.py               # gera analise_tentativas.csv e analise_questoes.csv
│   ├── gerar_graficos.py              # figuras das duas rodadas
│   └── ilustracoes/
│       └── curva_cci.py               # ilustração das Curvas Características do Item
├── .env.example                       # modelo das variáveis de ambiente
├── requirements.txt
└── .gitignore
```

### O que cada script faz

| Script | Função |
|---|---|
| `simular_respondentes.py` | Para cada respondente: abre a tentativa (`mod_quiz_start_attempt`), lê a prova e mapeia cada *slot* ao `questionid` direto no MariaDB, calcula a probabilidade de acerto pelo modelo de Rasch, sorteia a alternativa, envia (`mod_quiz_process_attempt`) e registra o resultado. Retoma de onde parou se for interrompido. |
| `balanceador_quiz.py` | Serviço contínuo. Calibra a dificuldade dos itens pelo histórico, detecta tentativas recém-abertas e sem resposta, monta a prova balanceada e atualiza `mdl_question_attempts` e `mdl_question_attempt_step_data`. |
| `extrair_dados.py` | Consolida, por prova, proficiência, nota observada, nota esperada, nota esperada em θ = 0, dificuldade média e nível de dificuldade. Consolida, por questão, taxa de acerto, exposição e correlação ponto-bisserial. |
| `gerar_graficos.py` | Gera as figuras da análise (dispersão θ × nota, distribuições, notas por nível de dificuldade, acerto empírico × esperado) em PNG (300 DPI) e PDF vetorial. |
| `ilustracoes/curva_cci.py` | Gera a figura ilustrativa das Curvas Características do Item usada na fundamentação teórica. |

## Como reproduzir o experimento

### Pré-requisitos

- [Docker](https://www.docker.com/) com Docker Compose (o experimento foi desenvolvido com Docker Desktop 4.98.0 no Windows 11)
- Python 3 e `pip`

### 1. Clonar e instalar dependências

```bash
git clone https://github.com/<seu-usuario>/equalizacao-avaliacoes-moodle.git
cd equalizacao-avaliacoes-moodle

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configurar as variáveis de ambiente

```bash
cp .env.example .env
```

Preencha o `.env` com as credenciais do banco, do Moodle e do token dos serviços web. 

### 3. Subir o Moodle e o MariaDB

```bash
docker compose -f infra/docker-compose.yml up -d
```

O Moodle responde em `http://localhost:8080`. O MariaDB é publicado apenas na interface local, em `127.0.0.1:3307`, para ser acessado pelos scripts Python. Os dados persistem em volumes nomeados do Docker.

### 4. Configurar o Moodle (uma única vez)

1. Crie quatro categorias no banco de questões: **Enade**, **Algoritmos**, **Redes** e **Banco de Dados**.
2. Importe os itens no formato **Aiken** para cada categoria.
3. Crie um questionário de **10 questões sorteadas**, em ordem fixa por categoria (4 + 2 + 2 + 2), com tentativas ilimitadas e embaralhamento de alternativas desativado.
4. Habilite os serviços web REST, crie um usuário dedicado às tentativas e gere o token. As funções usadas são `mod_quiz_start_attempt`, `mod_quiz_get_attempt_data` e `mod_quiz_process_attempt`.
5. Confira se os `id_moodle` em `dados/entrada/banco_questoes.csv` correspondem aos IDs reais das questões na sua instância (`mdl_question.id`).

### 5. Rodada de controle (sorteio nativo)

O cenário do experimento é escolhido pela variável CENARIO, que aceita o valor "baseline" ou "balanceado", dependendo da rodada vigente.

Defina CENARIO como baseline e execute o simulador:

```bash
python src/simular_respondentes.py
```
Esta rodada gera o histórico de respostas que o balanceador usa para calibrar os itens.

### 6. Rodada balanceada

Altere CENARIO para balanceado. Em um terminal, inicie o serviço de balanceamento e deixe-o rodando:

```bash
python src/balanceador_quiz.py
```

Em outro terminal, execute os mesmos 800 respondentes:

```bash
python src/simular_respondentes.py
```
> O simulador ignora respondentes que já têm `id_tentativa_moodle` preenchido, o que permite retomar uma execução interrompida. Para refazer uma rodada do zero, limpe essa coluna em `dados/entrada/respondentes.csv`.

### 7. Extrair indicadores e gerar figuras

```bash
python src/extrair_dados.py
python src/gerar_graficos.py
python src/ilustracoes/curva_cci.py
```

As tabelas de análise ficam em `dados/gerados/` e as figuras em `resultados/`.

## Dados utilizados

O banco tem **62 itens objetivos** de múltipla escolha, com cinco alternativas cada:

| Tópico | Itens | Origem |
|---|---|---|
| Enade | 32 | Prova do Enade 2021 de Ciência da Computação (INEP), sem questões discursivas ou anuladas |
| Algoritmos | 10 | Autorais, elaboradas com auxílio de IA generativa |
| Redes de Computadores | 10 | Autorais, elaboradas com auxílio de IA generativa |
| Banco de Dados | 10 | Autorais, elaboradas com auxílio de IA generativa |

## Licença

O código deste repositório é distribuído sob a licença MIT. As questões do Enade são material público divulgado pelo INEP e permanecem sujeitas aos termos de uso do órgão.