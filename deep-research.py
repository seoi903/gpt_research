import asyncio
import os
import json
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any

from gpt_researcher.utils.enum import Tone
from backend.report_type import DetailedReport


class FileManager:
    def __init__(self, output_dir: str = "reports"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        self.markdown_file = None
        self.json_file = None
        
    def create_files(self, userId: str, query: str, mode: str):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_query = "".join(c for c in query if c.isalnum() or c in (' ', '-', '_'))[:30]
        safe_query = safe_query.replace(' ', '_')
        
        base_name = f"{timestamp}_{safe_query}"
        self.markdown_file = self.output_dir / f"{base_name}.md"
        self.json_file = self.output_dir / f"{base_name}.json"
        
        # 마크다운 파일 초기화
        with open(self.markdown_file, 'w', encoding='utf-8') as f:
            f.write(f"# {query}\n\n")
            f.write(f"**사용자:** {userId}\n")
            f.write(f"**모드:** {mode}\n")
            f.write(f"**생성일시:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            f.write("---\n\n")
        
        # JSON 파일 초기화
        initial_data = {
            "userId": userId,
            "query": query,
            "mode": mode,
            "created_at": datetime.now().isoformat(),
            "content": [],
            "final_report": "",
            "sources": []
        }
        
        with open(self.json_file, 'w', encoding='utf-8') as f:
            json.dump(initial_data, f, ensure_ascii=False, indent=2)
        
        return self.markdown_file, self.json_file
    
    def update_files(self, content: str, content_type: str = "text"):
        # 마크다운 파일 업데이트
        if self.markdown_file:
            with open(self.markdown_file, 'a', encoding='utf-8') as f:
                f.write(content + "\n")
        
        # JSON 파일 업데이트
        if self.json_file:
            with open(self.json_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            data["content"].append({
                "timestamp": datetime.now().isoformat(),
                "type": content_type,
                "content": content
            })
            
            with open(self.json_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
    
    def save_final_report_and_sources(self, final_report: str, sources: List[str]):
        # 마크다운 파일에 출처 추가
        if self.markdown_file and sources:
            with open(self.markdown_file, 'a', encoding='utf-8') as f:
                f.write("\n\n### References\n\n")
                for i, source in enumerate(sources, 1):
                    f.write(f"{i}. {source}\n")
        
        # JSON 파일 업데이트
        if self.json_file:
            with open(self.json_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            data["final_report"] = final_report
            data["sources"] = sources
            data["completed_at"] = datetime.now().isoformat()
            
            with open(self.json_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

    def extract_sources_from_report(self, report: str) -> List[str]:
        """리포트에서 출처 URL 추출 - 개선된 버전"""
        sources = []
        lines = report.split('\n')
        
        # References 섹션을 찾아서 출처 추출
        in_references = False
        for line in lines:
            line_lower = line.lower().strip()
            
            # References 섹션 시작 감지
            if any(keyword in line_lower for keyword in ['### References', '## references', '출처', 'sources']):
                in_references = True
                continue
            
            # References 섹션에서 URL 추출
            if in_references:
                # 다음 섹션이 시작되면 중단
                if line.startswith('#') and not any(keyword in line_lower for keyword in ['References', 'references', '출처', 'sources']):
                    break
                
                # URL 추출
                import re
                urls = re.findall(r'https?://[^\s\)\]]+', line)
                sources.extend(urls)
            
            # 전체 텍스트에서도 URL 추출 (fallback)
            elif 'http' in line:
                import re
                urls = re.findall(r'https?://[^\s\)\]]+', line)
                sources.extend(urls)
        
        return list(set(sources))  # 중복 제거


class RealtimeWebSocket:
    def __init__(self, file_manager: FileManager):
        self.file_manager = file_manager
    
    async def send_text(self, text: str):
        print(text, end='', flush=True)
        self.file_manager.update_files(text, "progress")
    
    async def send_json(self, data: dict):
        message = data.get('message', str(data))
        print(f"\n[{data.get('type', 'info').upper()}] {message}")
        self.file_manager.update_files(f"**{data.get('type', 'info').upper()}:** {message}", "status")


class ResearchSession:
    def __init__(self, userId: str = "user_001"):
        self.userId = userId
        self.context: List[Dict[str, Any]] = []
        self.file_manager = FileManager()
        
    def add_to_context(self, role: str, content: str):
        self.context.append({
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat()
        })
    
    def get_mode_from_input(self, user_input: str) -> str:
        user_input_lower = user_input.lower()
        if any(word in user_input_lower for word in ['챗봇', '채팅']):
            return 'chatbot'
        elif any(word in user_input_lower for word in ['딥리서치', '딥 리서치']):
            return 'deep-research'
        return 'deep-research'  # 기본값
    
    def should_modify(self, user_input: str) -> bool:
        user_input_lower = user_input.lower()
        return any(word in user_input_lower for word in ['수정', '바꿔', '변경', '작성', '삭제', '추가'])
    
    def should_finish(self, user_input: str) -> bool:
        user_input_lower = user_input.lower()
        return any(word in user_input_lower for word in ['마무리', '그만', '종료'])
    
    async def generate_report(self, query: str, mode: str, is_modification: bool = False, modification_request: str = ""):
        print(f"\n리포트 생성 시작...")
        print(f"사용자: {self.userId}")
        print(f"쿼리: {query}")
        print(f"모드: {mode}")
        if is_modification:
            print(f"수정 요청: {modification_request}")
        print("-" * 50)
        
        # 파일 생성 (수정 시에는 새로운 파일)
        if is_modification:
            modified_query = f"{query} (수정: {modification_request})"
        else:
            modified_query = query
            
        md_file, json_file = self.file_manager.create_files(self.userId, modified_query, mode)
        
        # 실시간 웹소켓 래퍼
        websocket = RealtimeWebSocket(self.file_manager)
        
        # 컨텍스트가 있으면 추가 정보로 활용
        context_info = ""
        if self.context:
            context_info = f"\n\n이전 대화 컨텍스트:\n"
            for ctx in self.context[-3:]:  # 최근 3개만 사용
                context_info += f"- {ctx['role']}: {ctx['content'][:100]}...\n"
        
        # 수정 요청이 있으면 쿼리에 추가
        final_query = query
        if is_modification and modification_request:
            final_query = f"{query}\n\n수정 요청: {modification_request}{context_info}"
        elif context_info:
            final_query = f"{query}{context_info}"
        
        # DetailedReport 생성 및 실행
        if mode == 'deep-research':
            detailed_report = DetailedReport(
                query=final_query,
                report_type="research_report",
                report_source="web_search",
                source_urls=[],
                # config_path=None,
                # tone=Tone.FORMAL,
                # websocket=websocket,
                subtopics=[],
                headers={}
            )
            
            # 리포트 생성
            final_report = await detailed_report.run()
            
            # 출처 추출 (DetailedReport에서 자동 포함됨)
            sources = self.extract_sources_from_report(final_report)
            
        else:  # chatbot 모드 (향후 구현)
            final_report = f"챗봇 모드는 현재 구현 중입니다.\n쿼리: {final_query}"
            sources = []
        
        # 최종 리포트 저장
        self.file_manager.update_files(f"\n\n## 최종 리포트\n\n{final_report}", "final_report")
        self.file_manager.save_final_report_and_sources(final_report, sources)
        
        # 컨텍스트에 추가
        self.add_to_context("user", query)
        self.add_to_context("assistant", final_report[:500] + "...")  # 요약만 저장
        
        print(f"\n\n리포트 생성 완료!")
        print(f"마크다운: {md_file}")
        print(f"JSON: {json_file}")
        
        return final_report
    
    def extract_sources_from_report(self, report: str) -> List[str]:
        """리포트에서 출처 URL 추출 - 개선된 버전"""
        sources = []
        lines = report.split('\n')
        
        # References 섹션을 찾아서 출처 추출
        in_references = False
        for line in lines:
            line_lower = line.lower().strip()
            
            # References 섹션 시작 감지
            if any(keyword in line_lower for keyword in ['### References', '## references', '출처', 'sources']):
                in_references = True
                continue
            
            # References 섹션에서 URL 추출
            if in_references:
                # 다음 섹션이 시작되면 중단
                if line.startswith('#') and not any(keyword in line_lower for keyword in ['references', '출처', 'sources']):
                    break
                
                # URL 추출
                import re
                urls = re.findall(r'https?://[^\s\)\]]+', line)
                sources.extend(urls)
            
            # 전체 텍스트에서도 URL 추출 (fallback)
            elif 'http' in line:
                import re
                urls = re.findall(r'https?://[^\s\)\]]+', line)
                sources.extend(urls)
        
        return list(set(sources))  # 중복 제거


async def main():
    # 환경변수 확인
    if not os.getenv('OPENAI_API_KEY'):
        print("OPENAI_API_KEY 환경변수를 설정해주세요.")
        return
    if not os.getenv('TAVILY_API_KEY'):
        print("TAVILY_API_KEY 환경변수를 설정해주세요.")
        return
    
    session = ResearchSession()
    
    while True:
        # 쿼리 입력
        query = input("\n검색어를 입력하세요: ").strip()
        if not query:
            print("검색어가 입력되지 않았습니다.")
            continue
        
        # 모드 선택
        print("\n챗봇과 딥리서치 중 어떤 모드를 사용하시겠어요?")
        mode_input = input("(예: 챗봇, 딥리서치): ").strip()
        mode = session.get_mode_from_input(mode_input)
        
        # 첫 번째 리포트 생성
        await session.generate_report(query, mode)
        
        # 수정/마무리 루프
        while True:
            print("\n보고서가 어떠신가요? 수정하고 싶다면 어떻게 수정할지, 혹은 이대로 마무리할지 말씀해주세요!")
            feedback = input("피드백: ").strip()
            
            if session.should_finish(feedback):
                print("프로그램을 종료합니다.")
                return
            elif session.should_modify(feedback):
                print("\n수정된 보고서를 생성합니다...")
                await session.generate_report(query, mode, is_modification=True, modification_request=feedback)
            else:
                print("명확하지 않은 입력입니다. '수정', '바꿔', '변경' 또는 '마무리', '그만', '종료' 등의 단어를 사용해주세요.")


if __name__ == "__main__":
    asyncio.run(main())