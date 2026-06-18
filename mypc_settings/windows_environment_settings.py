import os

from lk_utils import run_cmd_args
from neoprint import print


def update_user_environment(data: dict) -> None:
    for key, val in data.items():
        val = (
            ';'.join(val)
            .replace('/', '\\')
            .replace('http:\\\\', 'http://')
            .replace('https:\\\\', 'https://')
        )
        if os.environ.get(key) == val:
            print(key, val, ':v3s1')
        else:
            print(key, val, ':v4s1')
            print('setting key...')
            run_cmd_args('setx', key, val)
