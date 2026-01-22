# 颜色定义（补充YELLOW）
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # 重置颜色

# 核心配置（确保路径正确）
PROJECT_ROOT=~/chatapi  # Django项目根目录
PID_DIR=$PROJECT_ROOT/pids
REDIS_SERVER=$PROJECT_ROOT/redis-7.2.4/src/redis-server
REDIS_CONF=~/my_redis/redis.conf

# 第一步：创建PID目录（解决"No such file or directory"报错）
mkdir -p "$PID_DIR"
echo -e "${GREEN}✅ 已确保PID目录存在: $PID_DIR${NC}"

# 第二步：切换到Django项目根目录（解决Celery找不到chatapi模块）
cd "$PROJECT_ROOT" || {
    echo -e "${RED}❌ 无法进入项目根目录: $PROJECT_ROOT${NC}"
    exit 1
}
echo -e "${GREEN}✅ 已切换到项目根目录: $PWD${NC}"

# 第三步：启动Redis服务（后台运行）
echo -e "\n${GREEN}🚀 启动Redis服务...${NC}"
nohup "$REDIS_SERVER" "$REDIS_CONF" > "$PID_DIR/redis.log" 2>&1 &
REDIS_PID=$!
echo $REDIS_PID > "$PID_DIR/redis.pid"
echo -e "${GREEN}✅ Redis启动成功 (PID: $REDIS_PID)${NC}"

# 第四步：启动ASR Celery Worker（添加PROCESS_NAME环境变量）
echo -e "\n${GREEN}🚀 启动ASR Celery Worker...${NC}"
# 关键修改：添加 PROCESS_NAME=asr_worker 环境变量
nohup PROCESS_NAME=asr_worker celery -A chatapi worker --loglevel=info -Q asr_queue -c 1 -n asr_worker@%h > "$PID_DIR/asr_worker.log" 2>&1 &
ASR_PID=$!
echo $ASR_PID > "$PID_DIR/asr_worker.pid"
echo -e "${GREEN}✅ ASR Worker启动成功 (PID: $ASR_PID)${NC}"

# 第五步：启动LLM Celery Worker（添加PROCESS_NAME环境变量）
echo -e "\n${GREEN}🚀 启动LLM Celery Worker...${NC}"
# 关键修改：添加 PROCESS_NAME=llm_worker 环境变量
nohup PROCESS_NAME=llm_worker celery -A chatapi worker --loglevel=info -Q llm_queue -c 1 -n llm_worker@%h > "$PID_DIR/llm_worker.log" 2>&1 &
LLM_PID=$!
echo $LLM_PID > "$PID_DIR/llm_worker.pid"
echo -e "${GREEN}✅ LLM Worker启动成功 (PID: $LLM_PID)${NC}"

# 第六步：启动Django开发服务器（禁用自动重载，避免重复加载）
echo -e "\n${GREEN}🚀 启动Django Server...${NC}"
echo -e "${YELLOW}⚠️  Django已禁用自动重载，按Ctrl+C停止${NC}"
# 关键修改：添加 --noreload 禁用自动重载，避免base.py被加载两次
python manage.py runserver --noreload

# echo -e "\n${GREEN}🎉 所有服务启动完成！${NC}"
echo -e "${YELLOW}📝 日志文件位于: $PID_DIR${NC}"