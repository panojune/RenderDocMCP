# RenderDoc MCP Server

RenderDoc UI 확장 기능으로 동작하는 MCP 서버. AI 어시스턴트가 RenderDoc 캡처 데이터에 접근해 그래픽스 디버깅을 돕는다.

## 아키텍처

```
Claude/AI Client (stdio)
        │
        ▼
MCP Server Process (Python + FastMCP 2.0)
        │ File-based IPC (%TEMP%/renderdoc_mcp/)
        ▼
RenderDoc Process (Extension)
```

RenderDoc 내장 Python 에는 socket 모듈이 없어서 파일 기반 IPC 로 통신한다.

## 설치

### 1. RenderDoc 확장 기능 설치

```bash
python scripts/install_extension.py
```

확장 기능은 `%APPDATA%\qrenderdoc\extensions\renderdoc_mcp_bridge` 에 설치된다.

### 2. RenderDoc 에서 확장 기능 활성화

1. RenderDoc 실행
2. Tools > Manage Extensions
3. "RenderDoc MCP Bridge" 활성화

### 3. MCP 서버 설치

```bash
uv tool install
uv tool update-shell  # PATH 에 추가
```

셸을 다시 시작하면 `renderdoc-mcp` 명령을 쓸 수 있다.

> **Note**: `--editable` 을 붙이면 소스 코드 변경이 바로 반영된다 (개발할 때 편리).
> 안정 버전으로 설치하려면 `uv tool install .` 을 사용한다.

### 4. MCP 클라이언트 설정

#### Claude Desktop

`claude_desktop_config.json` 에 추가:

```json
{
  "mcpServers": {
    "renderdoc": {
      "command": "renderdoc-mcp"
    }
  }
}
```

#### Claude Code

`.mcp.json` 에 추가:

```json
{
  "mcpServers": {
    "renderdoc": {
      "command": "renderdoc-mcp"
    }
  }
}
```

## 사용법

1. RenderDoc 을 실행하고 캡처 파일 (.rdc) 을 연다
2. MCP 클라이언트 (Claude 등) 에서 RenderDoc 데이터에 접근한다

## MCP 도구 목록

| 도구 | 설명 |
|--------|------|
| `get_capture_status` | 캡처 로드 상태 확인 |
| `get_draw_calls` | 드로우 콜 목록을 계층 구조로 조회 |
| `get_draw_call_details` | 특정 드로우 콜의 상세 정보 조회 |
| `get_shader_info` | 셰이더 소스 코드와 상수 버퍼 값 조회 |
| `get_buffer_contents` | 버퍼 내용 조회 (Base64) |
| `get_texture_info` | 텍스처 메타데이터 조회 |
| `get_texture_data` | 텍스처 픽셀 데이터 조회 (Base64) |
| `get_pipeline_state` | 파이프라인 상태 조회 |
| `get_render_state` | 뷰포트/시저, Vulkan 래스터/블렌드/렌더 패스 상태, Post-VS 정점 |
| `get_shader_bytecode` | 바인딩된 셰이더의 바이트코드 (SPIR-V 등, base64) |
| `replace_shader_and_read` | 셰이더를 교체해 이벤트를 다시 실행하고 텍스처를 읽음 (원격 재생 지원, 끝나면 원래대로 되돌림) |

## 사용 예

### 드로우 콜 목록 조회

```
get_draw_calls(include_children=true)
```

### 셰이더 정보 조회

```
get_shader_info(event_id=123, stage="pixel")
```

### 파이프라인 상태 조회

```
get_pipeline_state(event_id=123)
```

### 텍스처 데이터 조회

```
# 2D 텍스처의 mip 0 조회
get_texture_data(resource_id="ResourceId::123")

# 특정 mip 레벨 조회
get_texture_data(resource_id="ResourceId::123", mip=2)

# 큐브맵의 특정 면 조회 (0=X+, 1=X-, 2=Y+, 3=Y-, 4=Z+, 5=Z-)
get_texture_data(resource_id="ResourceId::456", slice=3)

# 3D 텍스처의 특정 깊이 슬라이스 조회
get_texture_data(resource_id="ResourceId::789", depth_slice=5)
```

### 버퍼 데이터 일부 조회

```
# 버퍼 전체 조회
get_buffer_contents(resource_id="ResourceId::123")

# 오프셋 256 부터 512 바이트 조회
get_buffer_contents(resource_id="ResourceId::123", offset=256, length=512)
```

## 요구 사항

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)
- RenderDoc 1.20+

> **Note**: 동작 확인은 Windows + DirectX 11 환경에서만 했습니다.
> Linux/macOS + Vulkan/OpenGL 환경에서도 동작할 수 있지만 검증하지 않았습니다.

## 라이선스

MIT
