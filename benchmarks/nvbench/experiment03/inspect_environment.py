"""Record non-destructive local environment diagnostics."""
import json
import shutil
import subprocess
from pathlib import Path


def execute(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=10, check=False)
        return {'exit_code': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'error': str(exc)}


def main():
    result = {'nvidia': execute(['nvidia-smi']), 'nvcc': shutil.which('nvcc'), 'ninja': shutil.which('ninja'),
              'docker_images': execute(['docker', 'images', '--format', '{{.Repository}}:{{.Tag}} {{.Size}}']),
              'docker_containers': execute(['docker', 'ps', '-a', '--format', '{{.Names}} {{.Image}} {{.Status}}'])}
    path = Path('benchmarks/nvbench/experiment03/results/environment_probe.json')
    path.write_text(json.dumps(result, indent=2) + '\n')
    print(path)


if __name__ == '__main__':
    main()
