"""Desligamento do Windows solicitado pelo painel da Draquinhaflix."""
import os
from pathlib import Path
import subprocess
import threading
import time


class Desligamento:
    def __init__(self):
        self._lock = threading.Lock()
        self._timer = None
        self._quando = None
        self._executando = False
        self._erro = ''

    def _estado(self):
        return {'quando': self._quando, 'executando': self._executando, 'erro': self._erro}

    def estado(self):
        with self._lock:
            return self._estado()

    def definir(self, acao, minutos=None):
        if os.name != 'nt':
            raise ValueError('O desligamento pelo site requer Windows.')
        if acao not in ('agendar', 'agora', 'cancelar'):
            raise ValueError('Ação de energia inválida.')
        if acao == 'agendar':
            if type(minutos) is not int or not 1 <= minutos < threading.TIMEOUT_MAX // 60:
                raise ValueError('Informe um número inteiro de minutos maior que zero.')
            segundos = minutos * 60
        else:
            segundos = 5
        with self._lock:
            if self._executando:
                raise ValueError('O pedido de desligamento já foi enviado ao Windows.')
            if self._timer:
                self._timer.cancel()
            self._timer = None
            self._quando = None
            self._erro = ''
            if acao != 'cancelar':
                timer = threading.Timer(segundos, self._desligar)
                timer.daemon = True
                self._timer = timer
                self._quando = time.time() + segundos
                timer.start()
            return self._estado()

    def _desligar(self):
        with self._lock:
            if threading.current_thread() is not self._timer:
                return
            self._timer = None
            self._quando = None
            self._executando = True
        try:
            exe = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'shutdown.exe'
            subprocess.run([str(exe), '/s', '/t', '0'], check=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as exc:
            with self._lock:
                self._executando = False
                self._erro = 'O Windows recusou o pedido de desligamento.'
            print(f'Falha ao solicitar desligamento: {exc}', flush=True)
