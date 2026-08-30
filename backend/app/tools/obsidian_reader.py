"""
Obsidian Vault 读取工具
供 DSH 在开发时检索记忆库中的笔记
"""

import os
import re
from pathlib import Path
from typing import List, Dict, Optional, Tuple

# ===== 配置 =====
# 你的 Obsidian Vault 路径（如果不同，请修改）
VAULT_PATH = Path("G:\Obsidian\AI_Project_Memory")

# 排除的目录（不索引）
EXCLUDE_DIRS = {".git", ".obsidian", ".trash", "node_modules", "06-Archive"}

# 只索引这些目录（None 表示所有，但排除 EXCLUDE_DIRS）
INCLUDE_DIRS = [
    "01-Projects/Active/stock-tool/knowledge",
    "01-Projects/Active/stock-tool",
    "02-Agents/deepseek/skills",
    "03-Knowledge",
]


# ===== 核心函数 =====

def list_all_notes(vault_path: Path = VAULT_PATH) -> List[Path]:
    """列出 Vault 中所有 .md 文件（排除 EXCLUDE_DIRS）"""
    md_files = []
    for md_file in vault_path.rglob("*.md"):
        # 检查是否在排除目录中
        if any(excl in md_file.parts for excl in EXCLUDE_DIRS):
            continue
        md_files.append(md_file)
    return md_files


def read_note(file_path: Path) -> Dict[str, str]:
    """读取单个 .md 文件，返回 {path, content, title}"""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        # 提取标题（第一个 # 标题）
        title_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
        title = title_match.group(1) if title_match else file_path.stem
        return {
            "path": str(file_path.relative_to(VAULT_PATH)),
            "title": title,
            "content": content,
        }
    except Exception as e:
        return {"path": str(file_path), "title": file_path.stem, "content": f"读取失败: {e}"}


def search_notes(query: str, vault_path: Path = VAULT_PATH) -> List[Dict[str, str]]:
    """在 Vault 中全文搜索，返回匹配的笔记列表"""
    results = []
    query_lower = query.lower()
    for md_file in list_all_notes(vault_path):
        try:
            with open(md_file, "r", encoding="utf-8") as f:
                content = f.read()
            if query_lower in content.lower():
                # 截取包含关键词的上下文（前后各 100 字符）
                idx = content.lower().find(query_lower)
                start = max(0, idx - 100)
                end = min(len(content), idx + len(query) + 100)
                context = content[start:end].replace("\n", " ")
                results.append({
                    "path": str(md_file.relative_to(vault_path)),
                    "title": read_note(md_file)["title"],
                    "snippet": f"...{context}...",
                    "full_content": content if len(content) < 2000 else content[:2000] + "...(截断)",
                })
        except Exception:
            continue
    return results


def get_note_by_path(relative_path: str, vault_path: Path = VAULT_PATH) -> Optional[str]:
    """根据相对路径读取笔记全文"""
    full_path = vault_path / relative_path
    if full_path.exists():
        try:
            with open(full_path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            return f"读取失败: {e}"
    return None


def get_project_knowledge(project_name: str = "stock-tool") -> List[Dict[str, str]]:
    """获取某个项目的所有知识库文件"""
    knowledge_path = VAULT_PATH / "01-Projects" / "Active" / project_name / "knowledge"
    results = []
    if knowledge_path.exists():
        for md_file in knowledge_path.rglob("*.md"):
            results.append(read_note(md_file))
    return results


def get_skills() -> List[Dict[str, str]]:
    """获取所有技能素材（skills/ 目录）"""
    skills_path = VAULT_PATH / "02-Agents" / "deepseek" / "skills"
    results = []
    if skills_path.exists():
        for md_file in skills_path.rglob("*.md"):
            results.append(read_note(md_file))
    return results


# ===== 命令行快速测试 =====

if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "search":
        query = sys.argv[2] if len(sys.argv) > 2 else "早盘宝"
        print(f"🔍 搜索关键词: {query}\n")
        results = search_notes(query)
        print(f"找到 {len(results)} 个结果:\n")
        for r in results[:10]:
            print(f"📄 {r['title']}")
            print(f"  路径: {r['path']}")
            print(f"  摘要: {r['snippet'][:150]}...\n")
    else:
        print("📚 Obsidian Vault 读取工具")
        print(f"Vault 路径: {VAULT_PATH}")
        print(f"总笔记数: {len(list_all_notes())}")
        print("\n用法:")
        print("  python obsidian_reader.py search <关键词>")
        print("\n示例:")
        print("  python obsidian_reader.py search 早盘宝")