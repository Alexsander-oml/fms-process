#!/usr/bin/env python3
"""
FMS (simples) - lança e monitora a execução de binários.
Versão: implementação em Python, estilo direto e comentários em português informal.

Como funciona (resumão):
- O usuário informa a quota total de CPU do FMS (em segundos).
- Em um laço, o usuário fornece um comando/binário, timeout e limite de memória.
- O FMS lança o processo, cria uma thread que monitora (1x/s) e coleta uso de CPU e memória.
- Se timeout, memória ou quota de CPU forem excedidos, o processo monitorado é morto.
- Quota de CPU só é descontada quando o processo foi lançado com sucesso.

Dependência: psutil (instalar via pip)
"""

import shlex
import subprocess
import threading
import time
import queue
from dataclasses import dataclass
from typing import Optional, List, Tuple

try:
    import psutil
except ImportError:
    print("Módulo 'psutil' não encontrado. Rode: pip install -r requirements.txt")
    raise


@dataclass
class RunConfig:
    # o que vai ser executado e quais limites aquele teste tem
    command: List[str]
    timeout_s: Optional[float]
    mem_limit_mb: Optional[float]


@dataclass
class RunResult:
    # o resumo do que aconteceu naquela execução
    launch_ok: bool
    reason: str
    exit_code: Optional[int]
    wall_time_s: float
    cpu_user_s: float
    cpu_sys_s: float
    cpu_total_s: float
    max_rss_mb: float
    launch_error: Optional[str] = None


def parse_positive_float(text: str, allow_empty: bool = False) -> Optional[float]:
    # lê número digitado pelo usuário e garante que ele faça sentido
    text = text.strip()
    if allow_empty and text == "":
        return None
    value = float(text)
    if value <= 0:
        raise ValueError("valor deve ser maior que zero")
    return value


def safe_input(prompt: str) -> Optional[str]:
    # evita crash quando a entrada acaba de repente (EOF)
    try:
        return input(prompt)
    except EOFError:
        return None


def kill_process_tree(proc: psutil.Process) -> None:
    # mata o processo principal e tudo que ele tiver criado embaixo
    try:
        children = proc.children(recursive=True)
    except psutil.Error:
        children = []

    for child in reversed(children):
        try:
            child.kill()
        except psutil.Error:
            pass

    try:
        proc.kill()
    except psutil.Error:
        pass


def get_tree_cpu_and_rss(root_proc: psutil.Process) -> Tuple[float, float, float]:
    # soma CPU da árvore toda e pega o maior uso de memória visto
    procs = [root_proc]
    try:
        procs.extend(root_proc.children(recursive=True))
    except psutil.Error:
        pass

    user_total = 0.0
    sys_total = 0.0
    max_rss = 0

    for p in procs:
        try:
            c = p.cpu_times()
            user_total += getattr(c, "user", 0.0)
            sys_total += getattr(c, "system", 0.0)
            rss = p.memory_info().rss
            if rss > max_rss:
                max_rss = rss
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    return user_total, sys_total, max_rss / (1024 * 1024)


def monitor_process(
    root_proc: psutil.Process,
    cfg: RunConfig,
    remaining_cpu_getter,
    stop_event: threading.Event,
    events_q: queue.Queue,
    sample_period_s: float = 1.0,
) -> None:
    # essa thread fica olhando o processo de tempos em tempos
    start = time.monotonic()
    max_rss_mb = 0.0

    while not stop_event.is_set():
        try:
            if not root_proc.is_running():
                events_q.put(("finished_detected", None))
                return
        except psutil.Error:
            events_q.put(("finished_detected", None))
            return

        user_s, sys_s, rss_mb = get_tree_cpu_and_rss(root_proc)
        cpu_total_s = user_s + sys_s
        elapsed = time.monotonic() - start
        max_rss_mb = max(max_rss_mb, rss_mb)

        # manda os números mais recentes para a thread principal mostrar no terminal
        events_q.put(
            (
                "progress",
                {
                    "elapsed_s": elapsed,
                    "cpu_user_s": user_s,
                    "cpu_sys_s": sys_s,
                    "cpu_total_s": cpu_total_s,
                    "rss_mb": rss_mb,
                    "max_rss_mb": max_rss_mb,
                },
            )
        )

        if cfg.timeout_s is not None and elapsed >= cfg.timeout_s:
            events_q.put(("kill_reason", "timeout"))
            return

        if cfg.mem_limit_mb is not None and max_rss_mb > cfg.mem_limit_mb:
            events_q.put(("kill_reason", "memory_limit"))
            return

        if cpu_total_s > remaining_cpu_getter():
            events_q.put(("kill_reason", "cpu_quota"))
            return

        stop_event.wait(sample_period_s)


def run_one_command(cfg: RunConfig, remaining_cpu_s: float) -> RunResult:
    # tenta abrir o programa pedido pelo usuário
    try:
        child = subprocess.Popen(
            cfg.command,
            stdin=subprocess.PIPE,
            stdout=None,
            stderr=None,
            text=True,
        )
    except Exception as e:
        # se nem conseguiu abrir, devolve erro sem descontar quota
        return RunResult(
            launch_ok=False,
            reason="launch_error",
            exit_code=None,
            wall_time_s=0.0,
            cpu_user_s=0.0,
            cpu_sys_s=0.0,
            cpu_total_s=0.0,
            max_rss_mb=0.0,
            launch_error=str(e),
        )

    try:
        # pequena comunicação entre processos: mandamos uma mensagem no stdin do filho
        if child.stdin is not None:
            child.stdin.write("FMS_START\n")
            child.stdin.flush()
            child.stdin.close()
    except Exception:
        pass

    root = psutil.Process(child.pid)
    events_q: queue.Queue = queue.Queue()
    stop_event = threading.Event()

    mon_thread = threading.Thread(
        target=monitor_process,
        args=(root, cfg, lambda: remaining_cpu_s, stop_event, events_q, 1.0),
        daemon=True,
    )
    mon_thread.start()

    # depois que o programa começa, a thread principal fica lendo os eventos da monitoração
    start = time.monotonic()
    kill_reason = None
    last_progress = {
        "elapsed_s": 0.0,
        "cpu_user_s": 0.0,
        "cpu_sys_s": 0.0,
        "cpu_total_s": 0.0,
        "rss_mb": 0.0,
        "max_rss_mb": 0.0,
    }

    while True:
        if child.poll() is not None:
            # se o programa terminou sozinho, sai do laço
            break

        try:
            event_type, payload = events_q.get(timeout=0.2)
        except queue.Empty:
            continue

        if event_type == "progress":
            # imprime o status da execução em tempo real
            last_progress = payload
            print(
                f"[monitor] tempo={payload['elapsed_s']:.1f}s | "
                f"cpu(u/s/t)={payload['cpu_user_s']:.2f}/{payload['cpu_sys_s']:.2f}/{payload['cpu_total_s']:.2f}s | "
                f"rss={payload['rss_mb']:.1f}MB | max_rss={payload['max_rss_mb']:.1f}MB"
            )
        elif event_type == "kill_reason":
            # chegou em um limite, então mata o processo
            kill_reason = payload
            kill_process_tree(root)
            break
        elif event_type == "finished_detected":
            break

    stop_event.set()
    mon_thread.join(timeout=1.0)

    try:
        user_s, sys_s, max_rss_mb = get_tree_cpu_and_rss(root)
    except psutil.Error:
        # se o processo já morreu, usa o último valor visto
        user_s = last_progress["cpu_user_s"]
        sys_s = last_progress["cpu_sys_s"]
        max_rss_mb = last_progress["max_rss_mb"]

    cpu_total_s = user_s + sys_s
    wall_s = time.monotonic() - start
    exit_code = child.poll()

    if kill_reason == "timeout":
        reason = "timeout"
    elif kill_reason == "memory_limit":
        reason = "memory_limit"
    elif kill_reason == "cpu_quota":
        reason = "cpu_quota"
    else:
        reason = "finished"

    return RunResult(
        launch_ok=True,
        reason=reason,
        exit_code=exit_code,
        wall_time_s=wall_s,
        cpu_user_s=user_s,
        cpu_sys_s=sys_s,
        cpu_total_s=cpu_total_s,
        max_rss_mb=max_rss_mb,
    )


def main() -> None:
    # interface simples no terminal: pergunta, executa, mostra resultado, repete
    print("=== FMS - Sistema simples de monitoramento ===")
    print("Rode binários e controle tempo de CPU, memória e timeout.")
    print()

    while True:
        # a primeira coisa é definir quanto CPU total o FMS ainda pode gastar
        s = safe_input("Informe a quota TOTAL de CPU do FMS (segundos): ")
        if s is None:
            print("Entrada EOF detectada. Encerrando FMS.")
            return
        try:
            total_cpu_quota_s = parse_positive_float(s)
            break
        except Exception as e:
            print(f"Entrada inválida: {e}")

    remaining_cpu_s = total_cpu_quota_s

    while remaining_cpu_s > 0:
        # enquanto ainda tem quota, ele pede mais um programa pra testar
        print()
        print(f"Quota de CPU restante no FMS: {remaining_cpu_s:.2f}s")
        cmdline_raw = safe_input("Informe o comando/binário (ou 'sair'): ")
        if cmdline_raw is None:
            print("Entrada EOF detectada. Encerrando FMS.")
            break
        cmdline = cmdline_raw.strip()
        if cmdline.lower() in ("sair", "exit", "quit"):
            break
        if not cmdline:
            print("Comando vazio, tente novamente.")
            continue

        try:
            # aqui entra o comando exato que será executado
            command = shlex.split(cmdline, posix=False)
            if not command:
                print("Comando inválido.")
                continue
        except ValueError as e:
            print(f"Falha ao interpretar comando: {e}")
            continue

        try:
            # timeout e memória podem ficar vazios; vazio quer dizer sem limite
            t_raw = safe_input("Timeout em segundos (Enter para sem limite): ")
            if t_raw is None:
                timeout_s = None
            else:
                timeout_s = parse_positive_float(t_raw, allow_empty=True)

            m_raw = safe_input("Limite de memória em MB (Enter para sem limite): ")
            if m_raw is None:
                mem_limit_mb = None
            else:
                mem_limit_mb = parse_positive_float(m_raw, allow_empty=True)
        except Exception as e:
            print(f"Entrada inválida: {e}")
            continue

        cfg = RunConfig(command=command, timeout_s=timeout_s, mem_limit_mb=mem_limit_mb)

        print()
        # aqui realmente lança o programa do usuário
        print(f"Iniciando: {' '.join(cfg.command)}")
        result = run_one_command(cfg, remaining_cpu_s)

        if not result.launch_ok:
            # se falhou para abrir, volta e não desconta quota
            print(f"Falha ao lançar processo: {result.launch_error}")
            print("Quota de CPU NÃO foi descontada (requisito recomendado).")
            continue

        # desconta o CPU usado só depois que a execução foi aceita e acompanhada
        remaining_cpu_s -= result.cpu_total_s
        if remaining_cpu_s < 0:
            remaining_cpu_s = 0.0

        print()
        print("=== Resultado da execução ===")
        print(f"Motivo do término: {result.reason}")
        print(f"Código de saída: {result.exit_code}")
        print(f"Tempo de relógio: {result.wall_time_s:.2f}s")
        print(f"CPU usuário: {result.cpu_user_s:.2f}s")
        print(f"CPU sistema: {result.cpu_sys_s:.2f}s")
        print(f"CPU total: {result.cpu_total_s:.2f}s")
        print(f"Memória máxima (RSS): {result.max_rss_mb:.2f}MB")
        print(f"Quota de CPU restante: {remaining_cpu_s:.2f}s")

        if result.reason == "memory_limit":
            print("Limite de memória extrapolado. Encerrando FMS.")
            break

        if result.reason == "cpu_quota":
            print("Quota de CPU extrapolada. Encerrando FMS.")
            break

        if remaining_cpu_s <= 0:
            print("Quota de CPU esgotada. Encerrando FMS.")
            break

        if result.reason == "timeout":
            print("Timeout do processo monitorado atingido. FMS continua em execução.")

    print()
    print("FMS encerrado.")


if __name__ == "__main__":
    main()
