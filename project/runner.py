import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def run_class(path, function, args, runtime=None):
    path = Path(path).resolve()
    jar = Path(runtime).resolve() if runtime else HERE/'runtime'/'funny-runtime.jar'
    if runtime and not jar.is_file():
        raise ValueError(f'Не найден runtime: {jar}')
    with tempfile.TemporaryDirectory() as temp:
        sources = [str(HERE/'runtime'/'FunnyRunner.java')]
        if jar.is_file():
            cp = os.pathsep.join([str(path.parent),str(jar),temp])
        else:
            cp = os.pathsep.join([str(path.parent),temp])
            sources.append(str(HERE/'runtime'/'ImmutableIntArray.java'))
        subprocess.run(['javac','-cp',cp,'-d',temp,*sources],check=True)
        return subprocess.run(['java','-Xverify:all','-cp',cp,'FunnyRunner',path.stem,function,*args],text=True,capture_output=True)
