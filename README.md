# FMS - Sistema simples de monitoramento

Projeto mínimo para o Trabalho I: lança e monitora execução de binários (CPU, memória, timeout).

## Pré-requisitos
- Python 3.10+
- pip

## Instalação rápida
No Windows (PowerShell ou CMD) ou Linux/macOS (terminal):

```bash
python -m venv .venv
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# Windows CMD
.\.venv\Scripts\activate.bat
# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
```

## Como rodar
Na pasta do projeto, com o virtualenv ativado:

```bash
python fms.py
```

## Uso rápido
- Informe a quota total de CPU do FMS em segundos.
- Informe o comando/binário a executar.
- Informe timeout ou Enter para sem limite.
- Informe limite de memória em MB ou Enter para sem limite.

## Exemplos de testes
- Teste normal: `python -c "import time; time.sleep(1)"`
- Teste de timeout: `python -c "import time; time.sleep(10)"`
- Teste de CPU alta: `python -c "while True: pass"`
- Teste de memória: `python -c "a=[]; [a.append('x'*1024*1024) for _ in range(100)]"`

## O que digitar em cada pergunta
- Quota total de CPU: `5`, `10`, `20`
- Comando/binário: um dos comandos acima
- Timeout: `2` para testar corte, ou Enter para sem limite
- Memória: `50` para testar corte, ou Enter para sem limite

## Resultados esperados
- `finished`: o programa terminou sozinho
- `timeout`: o tempo limite bateu
- `memory_limit`: passou da memória permitida
- `cpu_quota`: gastou mais CPU do que podia
- `launch_error`: o comando nem conseguiu abrir

## Roteiro bem direto de teste
1. Abra o terminal na pasta do projeto.
2. Ative o ambiente virtual.
3. Rode `python fms.py`.
4. Escolha um teste abaixo e copie as respostas.

### Teste 1 - normal
```text
quota total: 5
comando: python -c "import time; time.sleep(1)"
timeout: Enter
memória: Enter
```

### Teste 2 - timeout
```text
quota total: 5
comando: python -c "import time; time.sleep(10)"
timeout: 2
memória: Enter
```

### Teste 3 - CPU alta
```text
quota total: 3
comando: python -c "while True: pass"
timeout: Enter
memória: Enter
```

### Teste 4 - memória alta
```text
quota total: 10
comando: python -c "a=[]; [a.append('x'*1024*1024) for _ in range(100)]"
timeout: Enter
memória: 50
```

## Observações
- A quota de CPU só é descontada se o processo for lançado com sucesso.
- Se o timeout expirar, só o programa monitorado é encerrado; o FMS continua.
- Se memória ou quota de CPU do FMS for extrapolada, o FMS encerra.
