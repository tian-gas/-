#!/bin/bash

# 定义颜色输出
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # 重置颜色

# 核心配置（与启动脚本保持一致）
PROJECT_ROOT=~/chatapi
PID_DIR=$PROJECT_ROOT/pids
REDIS_CLI=$PROJECT_ROOT/redis-7.2.4/src/redis-cli
# Redis连接配置（根据你的redis.conf调整，默认6379）
REDIS_HOST="127.0.0.1"
REDIS_PORT="6379"
REDIS_PASSWORD="" # 如果有密码，填写：如 "your_redis_password"

# 停止等待时间（秒）
WAIT_TIME=10

# 确保PID目录存在
mkdir -p "$PID_DIR"

# 检查进程是否存活
is_process_running() {
    local pid=$1
    if ps -p "$pid" > /dev/null 2>&1; then
        return 0 # 进程存活
    else
        return 1 # 进程已退出
    fi
}

# 温和停止Celery/Django服务（通用函数）
stop_service_gracefully() {
    local service_name=$1
    local pid_file="$PID_DIR/$service_name.pid"
    
    # 检查PID文件是否存在
    if [ ! -f "$pid_file" ]; then
        echo -e "${YELLOW}⚠️  服务 $service_name 未运行（无PID文件）${NC}"
        return 0
    fi
    
    # 读取PID
    local pid=$(cat "$pid_file" | tr -d '[:space:]')
    if [ -z "$pid" ] || ! [[ "$pid" =~ ^[0-9]+$ ]]; then
        echo -e "${RED}❌ 服务 $service_name 的PID文件内容无效: $pid_file${NC}"
        rm -f "$pid_file"
        return 1
    fi
    
    # 检查进程是否存活
    if ! is_process_running "$pid"; then
        echo -e "${YELLOW}⚠️  服务 $service_name (PID: $pid) 已退出，清理PID文件${NC}"
        rm -f "$pid_file"
        return 0
    fi
    
    echo -e "${GREEN}🛑 正在停止 $service_name (PID: $pid)，等待$WAIT_TIME秒...${NC}"
    
    # 发送终止信号 SIGTERM
    kill -TERM "$pid" > /dev/null 2>&1
    
    # 等待并检查进程是否退出
    local wait_count=0
    while is_process_running "$pid" && [ $wait_count -lt $WAIT_TIME ]; do
        sleep 1
        wait_count=$((wait_count + 1))
        echo -ne "${YELLOW}⏳ 等待退出... $wait_count/$WAIT_TIME 秒\r${NC}"
    done
    echo -e "\n"
    
    # 检查是否仍在运行
    if is_process_running "$pid"; then
        echo -e "${YELLOW}⚠️  $service_name 未退出，尝试强制终止...${NC}"
        kill -KILL "$pid" > /dev/null 2>&1
        sleep 2
        
        if is_process_running "$pid"; then
            echo -e "${RED}❌ 无法终止 $service_name (PID: $pid)${NC}"
            return 1
        else
            echo -e "${GREEN}✅ $service_name (PID: $pid) 已强制终止${NC}"
        fi
    else
        echo -e "${GREEN}✅ $service_name (PID: $pid) 已停止${NC}"
    fi
    
    # 清理PID文件
    rm -f "$pid_file"
    return 0
}

# 停止Redis（使用redis-cli shutdown）
stop_redis_gracefully() {
    local pid_file="$PID_DIR/redis.pid"
    local redis_pid=""
    
    # 读取Redis PID（用于兜底检查）
    if [ -f "$pid_file" ]; then
        redis_pid=$(cat "$pid_file" | tr -d '[:space:]')
    fi
    
    echo -e "${GREEN}🛑 正在通过redis-cli关闭Redis...${NC}"
    
    # 构建redis-cli shutdown命令
    local shutdown_cmd=("$REDIS_CLI" -h "$REDIS_HOST" -p "$REDIS_PORT")
    # 如果有密码，添加密码参数
    if [ -n "$REDIS_PASSWORD" ]; then
        shutdown_cmd+=("-a" "$REDIS_PASSWORD")
    fi
    # 添加shutdown命令
    shutdown_cmd+=("shutdown")
    
    # 执行Redis关闭
    if "${shutdown_cmd[@]}" > /dev/null 2>&1; then
        echo -e "${GREEN}✅ Redis已通过redis-cli关闭${NC}"
        # 清理PID文件
        rm -f "$pid_file"
        return 0
    else
        echo -e "${YELLOW}⚠️  redis-cli shutdown执行失败，尝试通过PID终止Redis${NC}"
        
        # 兜底：通过PID终止
        if [ -n "$redis_pid" ] && [[ "$redis_pid" =~ ^[0-9]+$ ]] && is_process_running "$redis_pid"; then
            # 先尝试SIGTERM
            kill -TERM "$redis_pid" > /dev/null 2>&1
            sleep 3
            
            if is_process_running "$redis_pid"; then
                # 再尝试SIGKILL
                kill -KILL "$redis_pid" > /dev/null 2>&1
                sleep 2
                
                if is_process_running "$redis_pid"; then
                    echo -e "${RED}❌ 无法终止Redis (PID: $redis_pid)${NC}"
                    return 1
                else
                    echo -e "${GREEN}✅ Redis (PID: $redis_pid) 已强制终止${NC}"
                fi
            else
                echo -e "${GREEN}✅ Redis (PID: $redis_pid) 已通过PID停止${NC}"
            fi
            rm -f "$pid_file"
            return 0
        else
            echo -e "${RED}❌ Redis未运行或无法获取有效PID${NC}"
            rm -f "$pid_file"
            return 1
        fi
    fi
}

# 主流程：按顺序停止服务
echo -e "${GREEN}=== 开始停止所有服务 ===${NC}"

# 1. 先停Django（业务入口）
stop_service_gracefully "django"

# 2. 再停Celery Worker（异步任务）
stop_service_gracefully "asr_worker"
stop_service_gracefully "llm_worker"

# 3. 最后停Redis
stop_redis_gracefully

echo -e "\n${GREEN}=== 所有服务停止操作完成 ===${NC}"