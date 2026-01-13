# chatapi

```bash
conda create -n chatapi python=3.10

conda activate agent
pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn

pip install -r requirements.txt

python manage.py makemigrations
python manage.py migrate

```

# 启动
```bash
python manage.py runserver 8007
# 或者
uvicorn chatapi.asgi:application --reload --host 127.0.0.1 --port 8007

```