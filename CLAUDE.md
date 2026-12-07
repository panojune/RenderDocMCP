# RenderDoc MCP Server

RenderDoc UI 확장 기능으로 동작하는 MCP 서버. AI 어시스턴트가 RenderDoc 캡처 데이터에 접근해 DirectX 11/12 그래픽스 디버깅을 돕는다.

## 아키텍처

**하이브리드 프로세스 분리 방식**:

```
Claude/AI Client (stdio)
        │
        ▼
MCP Server Process (표준 Python + FastMCP 2.0)
        │ File-based IPC (%TEMP%/renderdoc_mcp/)
        ▼
RenderDoc Process (Extension + File Polling)
```

## 프로젝트 구성

```
RenderDocMCP/
├── mcp_server/                        # MCP 서버
│   ├── server.py                      # FastMCP 엔트리 포인트
│   ├── config.py                      # 설정
│   └── bridge/
│       └── client.py                  # 파일 기반 IPC 클라이언트
│
├── renderdoc_extension/               # RenderDoc 확장 기능
│   ├── __init__.py                    # register()/unregister()
│   ├── extension.json                 # 매니페스트
│   ├── socket_server.py               # 파일 기반 IPC 서버
│   ├── request_handler.py             # 요청 처리
│   └── renderdoc_facade.py            # RenderDoc API 래퍼
│
└── scripts/
    └── install_extension.py           # 확장 기능 설치
```

## MCP 도구

| 도구 이름 | 설명 |
|---------|------|
| `list_captures` | 지정한 디렉터리의 .rdc 파일 목록 조회 |
| `open_capture` | 캡처 파일 열기 (열려 있던 캡처는 자동으로 닫힘) |
| `get_capture_status` | 캡처 로드 상태 확인 |
| `get_draw_calls` | 드로우 콜 목록 (계층 구조, 필터링 지원) |
| `get_frame_summary` | 프레임 전체 통계 (드로우 콜 수, 마커 목록 등) |
| `find_draws_by_shader` | 셰이더 이름으로 드로우 콜 역검색 |
| `find_draws_by_texture` | 텍스처 이름으로 드로우 콜 역검색 |
| `find_draws_by_resource` | 리소스 ID로 드로우 콜 역검색 |
| `get_draw_call_details` | 특정 드로우 콜 상세 |
| `get_action_timings` | 액션별 GPU 실행 시간 조회 |
| `get_shader_info` | 셰이더 소스 / 상수 버퍼 |
| `get_buffer_contents` | 버퍼 데이터 조회 (오프셋/길이 지정 가능) |
| `get_texture_info` | 텍스처 메타데이터 |
| `get_texture_data` | 텍스처 픽셀 데이터 조회 (mip/slice/3D 슬라이스 지원) |
| `get_pipeline_state` | 파이프라인 상태 전체 |
| `get_render_state` | 뷰포트/시저, Vulkan 래스터/블렌드/렌더 패스 상태, Post-VS 정점 |
| `get_shader_bytecode` | 바인딩된 셰이더의 바이트코드 (SPIR-V 등, base64) |
| `replace_shader_and_read` | 셰이더를 교체해 이벤트를 다시 실행하고 텍스처를 읽음 (원격 재생 지원, 끝나면 원래대로 되돌림) |

### get_draw_calls 필터링 옵션

```python
get_draw_calls(
    include_children=True,      # 자식 액션 포함
    marker_filter="Camera.Render",  # 이 마커 아래만 조회
    exclude_markers=["GUI.Repaint", "UIR.DrawChain"],  # 제외할 마커
    event_id_min=7372,          # event_id 범위 시작
    event_id_max=7600,          # event_id 범위 끝
    only_actions=True,          # 마커 제외 (드로우 콜만)
    flags_filter=["Drawcall", "Dispatch"],  # 특정 플래그만
)
```

### 캡처 관리 도구

```python
# 디렉터리 안의 캡처 파일 나열
list_captures(directory="D:\\captures")
# → {"count": 3, "captures": [{"filename": "game.rdc", "path": "...", "size_bytes": 12345, "modified_time": "..."}, ...]}

# 캡처 파일 열기 (열려 있던 캡처는 자동으로 닫힘)
open_capture(capture_path="D:\\captures\\game.rdc")
# → {"success": true, "filename": "game.rdc", "api": "D3D11"}
```

### 역검색 도구

```python
# 셰이더 이름으로 검색 (부분 일치)
find_draws_by_shader(shader_name="Toon", stage="pixel")

# 텍스처 이름으로 검색 (부분 일치)
find_draws_by_texture(texture_name="CharacterSkin")

# 리소스 ID로 검색 (완전 일치)
find_draws_by_resource(resource_id="ResourceId::12345")
```

### GPU 타이밍 조회

```python
# 모든 액션의 타이밍 조회
get_action_timings()
# → {"available": true, "unit": "CounterUnit.Seconds", "timings": [...], "total_duration_ms": 12.5, "count": 150}

# 특정 이벤트 ID만 조회
get_action_timings(event_ids=[100, 200, 300])

# 마커로 필터링
get_action_timings(marker_filter="Camera.Render", exclude_markers=["GUI.Repaint"])
```

**주의**: GPU 타이밍 카운터는 하드웨어/드라이버에 따라 쓸 수 없을 수 있습니다.
`available: false` 가 반환되면 그 캡처에서는 타이밍 정보를 얻을 수 없습니다.

## 통신 프로토콜

파일 기반 IPC:
- IPC 디렉터리: `%TEMP%/renderdoc_mcp/`
- `request.json`: 요청 (MCP 서버 → RenderDoc)
- `response.json`: 응답 (RenderDoc → MCP 서버)
- `lock`: 쓰는 중임을 나타내는 잠금 파일
- 폴링 간격: 100ms (RenderDoc 쪽)

## 개발 노트

- RenderDoc 내장 Python 에는 socket/QtNetwork 모듈이 없어서 파일 기반 IPC 를 사용
- RenderDoc 확장 기능은 Python 3.6 표준 라이브러리만 사용
- ReplayController 접근은 `BlockInvoke` 를 거쳐서 수행

## 참고 링크

- [FastMCP](https://github.com/jlowin/fastmcp)
- [RenderDoc Python API](https://renderdoc.org/docs/python_api/index.html)
- [RenderDoc Extension Registration](https://renderdoc.org/docs/how/how_python_extension.html)
