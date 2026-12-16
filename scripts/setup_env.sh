#!/usr/bin/env bash
# Cria um ambiente virtual (.venv) com uma versão de Python onde o NetSquid instala, e instala
# as dependências do projeto. Uso:
#   export NETSQUID_USER='seu_usuario'; export NETSQUID_PASS='sua_senha'
#   bash scripts/setup_env.sh            # tenta 3.11, 3.10, 3.12 nessa ordem
#   bash scripts/setup_env.sh 3.10       # força uma versão
# As credenciais ficam só nas variáveis de ambiente (nada é gravado em arquivo).
set -u
: "${NETSQUID_USER:?defina NETSQUID_USER}"
: "${NETSQUID_PASS:?defina NETSQUID_PASS}"
export PIP_DISABLE_PIP_VERSION_CHECK=1

python3 -m pip install -q --user uv >/dev/null 2>&1 || true
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || { echo "uv não encontrado"; exit 1; }

PASS_ENC=$(python3 -c 'import os,urllib.parse as u; print(u.quote(os.environ["NETSQUID_PASS"], safe=""))')
INDEX="https://${NETSQUID_USER}:${PASS_ENC}@pypi.netsquid.org"
VERSIONS=("$@"); [ ${#VERSIONS[@]} -eq 0 ] && VERSIONS=(3.11 3.10 3.12)

OK=""
for v in "${VERSIONS[@]}"; do
  echo "=== Tentando Python $v ==="
  rm -rf .venv
  uv venv --python "$v" --seed .venv >/dev/null 2>&1 || { echo "Python $v indisponível"; continue; }
  if .venv/bin/python -m pip install -q --extra-index-url "$INDEX" netsquid; then
    OK="$v"; break
  fi
  echo "NetSquid não instalou em Python $v"
done
[ -z "$OK" ] && { echo "NetSquid não instalou em nenhuma versão testada (${VERSIONS[*]}). Confira usuário/senha e as versões de Python suportadas."; exit 1; }
echo "=== NetSquid instalado com Python $OK ==="

PY=.venv/bin/python
$PY -m pip install -q torch --extra-index-url https://download.pytorch.org/whl/cpu
$PY -m pip install -q "qiskit==1.2.4" "qiskit-aer==0.15.1" "qiskit-machine-learning==0.8.1" "qiskit-algorithms==0.3.1" \
    pennylane h5py aiohttp fsspec scikit-learn pandas matplotlib networkx pytest ipykernel
$PY -m ipykernel install --user --name quantumgercom --display-name "Python (quantumgercom)"

$PY - <<'PYEOF'
import sys, importlib
print("Python", sys.version.split()[0])
for m in ["netsquid", "torch", "qiskit", "qiskit_aer", "qiskit_machine_learning", "pennylane", "h5py", "sklearn", "networkx"]:
    try:
        mod = importlib.import_module(m); print(f"  ok  {m} {getattr(mod, '__version__', '')}")
    except Exception as e:
        print(f"  ERRO {m}: {e}")
PYEOF
echo "Pronto. No notebook, escolha o kernel 'Python (quantumgercom)'. Testes: .venv/bin/python -m pytest tests -x -q"
