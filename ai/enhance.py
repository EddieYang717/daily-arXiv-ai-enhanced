import os
import json
import sys
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict
from queue import Queue
from threading import Lock
from pathlib import Path
# INSERT_YOUR_CODE
import requests

import dotenv
import argparse
from tqdm import tqdm

from pydantic import ValidationError
import langchain_core.exceptions
from langchain_openai import ChatOpenAI
from langchain.prompts import (
    ChatPromptTemplate,
    SystemMessagePromptTemplate,
    HumanMessagePromptTemplate,
)
if __package__:
    from .structure import Structure
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ai.structure import Structure
from arxiv_daily.storage import successful_ai, write_jsonl

if os.path.exists('.env'):
    dotenv.load_dotenv()
AI_DIR = Path(__file__).resolve().parent
template = (AI_DIR / "template.txt").read_text(encoding="utf-8")
system = (AI_DIR / "system.txt").read_text(encoding="utf-8")

FAILED_TLDR_VALUES = {
    "Summary generation failed",
    "Processing failed",
}
SENSITIVE_CHECK_ENABLED = os.environ.get("ENABLE_SENSITIVE_CHECK", "").lower() in {
    "1",
    "true",
    "yes",
    "on",
}

def load_research_profile() -> str:
    """Load the user's research profile from env or a local markdown file."""
    profile = os.environ.get("RESEARCH_PROFILE", "").strip()
    if profile:
        return profile

    profile_path = os.environ.get("RESEARCH_PROFILE_PATH") or AI_DIR.parent / "research_profile.md"
    try:
        with open(profile_path, "r") as f:
            return f.read().strip()
    except FileNotFoundError:
        return "No research profile configured. Assign low relevance unless the abstract is clearly aligned with common interests."

def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=str, required=True, help="jsonline data file")
    parser.add_argument("--max_workers", type=int, default=1, help="Maximum number of parallel workers")
    return parser.parse_args()

def process_single_item(chain, item: Dict, language: str) -> Dict:
    def is_sensitive(content: str) -> bool:
        """
        调用 spam.dw-dengwei.workers.dev 接口检测内容是否包含敏感词。
        返回 True 表示触发敏感词，False 表示未触发。
        """
        if not SENSITIVE_CHECK_ENABLED:
            return False
        if not content:
            return False

        try:
            resp = requests.post(
                "https://spam.dw-dengwei.workers.dev",
                json={"text": content},
                timeout=5
            )
            if resp.status_code == 200:
                result = resp.json()
                # 约定接口返回 {"sensitive": true/false, ...}
                return result.get("sensitive", False)
            else:
                # 如果接口异常，默认不触发敏感词
                print(f"Sensitive check failed with status {resp.status_code}", file=sys.stderr)
                return False
        except Exception as e:
            print(f"Sensitive check error: {type(e).__name__}", file=sys.stderr)
            return False

    def check_github_code(content: str) -> Dict:
        """提取并验证 GitHub 链接"""
        code_info = {}

        # 1. 优先匹配 github.com/owner/repo 格式
        github_pattern = r"https?://github\.com/([a-zA-Z0-9-_]+)/([a-zA-Z0-9-_\.]+)"
        match = re.search(github_pattern, content)
        
        if match:
            owner, repo = match.groups()
            # 清理 repo 名称，去掉可能的 .git 后缀或末尾的标点
            repo = repo.rstrip(".git").rstrip(".,)")
            
            full_url = f"https://github.com/{owner}/{repo}"
            code_info["code_url"] = full_url
            
            # 尝试调用 GitHub API 获取信息
            github_token = os.environ.get("TOKEN_GITHUB")
            headers = {"Accept": "application/vnd.github.v3+json"}
            if github_token:
                headers["Authorization"] = f"token {github_token}"
            
            try:
                api_url = f"https://api.github.com/repos/{owner}/{repo}"
                resp = requests.get(api_url, headers=headers, timeout=5)
                if resp.status_code == 200:
                    data = resp.json()
                    code_info["code_stars"] = data.get("stargazers_count", 0)
                    code_info["code_last_update"] = data.get("pushed_at", "")[:10]
            except Exception:
                # API 调用失败不影响主流程
                pass
            return code_info

        # 2. 如果没有 github.com，尝试匹配 github.io
        github_io_pattern = r"https?://[a-zA-Z0-9-_]+\.github\.io(?:/[a-zA-Z0-9-_\.]+)*"
        match_io = re.search(github_io_pattern, content)
        
        if match_io:
            url = match_io.group(0)
            # 清理末尾标点
            url = url.rstrip(".,)")
            code_info["code_url"] = url
            # github.io 不进行 star 和 update 判断
                
        return code_info

    # 检查 summary 字段
    if is_sensitive(item.get("summary", "")):
        return None

    # 检测代码可用性
    code_info = check_github_code(item.get("summary", ""))
    if code_info:
        item.update(code_info)

    """处理单个数据项"""
    # Default structure with meaningful fallback values
    default_ai_fields = {
        "tldr": "Summary generation failed",
        "motivation": "Motivation analysis unavailable",
        "method": "Method extraction failed",
        "result": "Result analysis unavailable",
        "conclusion": "Conclusion extraction failed",
        "relevance_score": 0,
        "relevance_reason": "Relevance scoring unavailable",
        "relevance_topics": []
    }
    
    try:
        response: Structure = chain.invoke({
            "language": language,
            "content": item['summary'],
            "research_profile": process_single_item.research_profile
        })
        item['AI'] = response.model_dump()
    except langchain_core.exceptions.OutputParserException as e:
        # 尝试从错误信息中提取 JSON 字符串并修复
        error_msg = str(e)
        partial_data = {}
        
        if "Function Structure arguments:" in error_msg:
            try:
                # 提取 JSON 字符串
                json_str = error_msg.split("Function Structure arguments:", 1)[1].strip().split('are not valid JSON')[0].strip()
                # 预处理 LaTeX 数学符号 - 使用四个反斜杠来确保正确转义
                json_str = json_str.replace('\\', '\\\\')
                # 尝试解析修复后的 JSON
                partial_data = json.loads(json_str)
            except Exception as json_e:
                print(f"Failed to parse JSON for {item.get('id', 'unknown')}: {type(json_e).__name__}", file=sys.stderr)
        
        # Merge partial data with defaults to ensure all fields exist
        item['AI'] = {**default_ai_fields, **partial_data}
        print(f"Using partial AI data for {item.get('id', 'unknown')}: {list(partial_data.keys())}", file=sys.stderr)
    except Exception as e:
        if isinstance(e, ValidationError):
            # Log only schema locations and error types, never the model response.
            fields = [(err['loc'], err['type']) for err in e.errors(include_input=False)]
            print(f"Validation issues for {item.get('id', 'unknown')}: {fields}", file=sys.stderr)
        print(f"Unexpected error for {item.get('id', 'unknown')}: {type(e).__name__}", file=sys.stderr)
        item['AI'] = default_ai_fields
    
    # Final validation to ensure all required fields exist
    for field in default_ai_fields.keys():
        if field not in item['AI']:
            item['AI'][field] = default_ai_fields[field]

    # 检查 AI 生成的所有字段
    for v in item.get("AI", {}).values():
        if is_sensitive(str(v)):
            return None
    return item

def process_all_items(data: List[Dict], model_name: str, language: str, max_workers: int, on_result=None) -> List[Dict]:
    """并行处理所有数据项"""
    process_single_item.research_profile = load_research_profile()

    api_key_configured = bool(os.environ.get("OPENAI_API_KEY"))
    base_url = os.environ.get("OPENAI_BASE_URL", "")
    print(f"OPENAI_API_KEY configured: {api_key_configured}", file=sys.stderr)
    print(f"OPENAI_BASE_URL configured: {bool(base_url)}", file=sys.stderr)
    llm = ChatOpenAI(model=model_name, timeout=120, max_retries=2).with_structured_output(Structure, method="function_calling")
    print('Connect to:', model_name, file=sys.stderr)
    
    prompt_template = ChatPromptTemplate.from_messages([
        SystemMessagePromptTemplate.from_template(system),
        HumanMessagePromptTemplate.from_template(template=template)
    ])

    chain = prompt_template | llm
    
    # 使用线程池并行处理
    processed_data = [None] * len(data)  # 预分配结果列表
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # 提交所有任务
        future_to_idx = {
            executor.submit(process_single_item, chain, item, language): idx
            for idx, item in enumerate(data)
        }
        
        # 使用tqdm显示进度
        for future in tqdm(
            as_completed(future_to_idx),
            total=len(data),
            desc="Processing items"
        ):
            idx = future_to_idx[future]
            try:
                result = future.result()
                processed_data[idx] = result
            except Exception as e:
                print(f"Item at index {idx} generated an exception: {type(e).__name__}", file=sys.stderr)
                # Add default AI fields to ensure consistency
                processed_data[idx] = data[idx]
                processed_data[idx]['AI'] = {
                    "tldr": "Processing failed",
                    "motivation": "Processing failed",
                    "method": "Processing failed",
                    "result": "Processing failed",
                    "conclusion": "Processing failed",
                    "relevance_score": 0,
                    "relevance_reason": "Processing failed",
                    "relevance_topics": []
                }
            if on_result is not None:
                on_result(data[idx]['id'], processed_data[idx])
    
    return processed_data

def has_successful_ai(item: Dict) -> bool:
    """Return True when an item has real AI output instead of fallback placeholders."""
    return successful_ai(item)

def main():
    args = parse_args()
    model_name = os.environ.get("MODEL_NAME", 'deepseek-chat')
    language = os.environ.get("LANGUAGE", 'Chinese')
    process_single_item.research_profile = load_research_profile()

    target_file = args.data.replace('.jsonl', f'_AI_enhanced_{language}.jsonl')

    # 读取数据
    data = []
    with open(args.data, "r") as f:
        for line in f:
            data.append(json.loads(line))

    # 去重
    seen_ids = set()
    unique_data = []
    for item in data:
        if item['id'] not in seen_ids:
            seen_ids.add(item['id'])
            unique_data.append(item)

    data = unique_data
    print('Open:', args.data, file=sys.stderr)
    
    # 并行处理所有数据
    processed_data = process_all_items(
        data,
        model_name,
        language,
        args.max_workers
    )

    written_items = [item for item in processed_data if item is not None]
    successful_ai_count = sum(1 for item in written_items if has_successful_ai(item))
    if len(written_items) != len(data) or successful_ai_count != len(data):
        print(
            "AI enhancement is incomplete; existing output has been preserved. "
            "Please check OPENAI_API_KEY, OPENAI_BASE_URL, and MODEL_NAME.",
            file=sys.stderr,
        )
        sys.exit(1)
    
    # 保存结果
    write_jsonl(target_file, written_items)

if __name__ == "__main__":
    main()
