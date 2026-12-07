"""
Debug service: raw render state, shader bytecode and on-replay shader replacement.

Written for (and verified on) RenderDoc 1.47 Vulkan captures replayed remotely on an
Android device (Adreno 650). Notes from that work:
- controller.DebugPixel kills the remote replay connection, so it is deliberately not exposed.
- Shader replacement (BuildTargetShader + ReplaceResource) works on remote replay and is the
  practical way to bisect driver/precision problems: swap in an edited shader, re-run the event,
  read the render target, then undo the replacement.
"""

import base64

import renderdoc as rd

from ..utils import Parsers


class DebugService:
    """Raw state / shader edit operations"""

    def __init__(self, ctx, invoke_fn):
        self.ctx = ctx
        self._invoke = invoke_fn

    # ------------------------------------------------------------------ #

    def get_render_state(self, event_id):
        """Viewport/scissor, Vulkan raster/blend/render-pass state and post-VS vertices"""
        if not self.ctx.IsCaptureLoaded():
            raise ValueError("No capture loaded")

        out = {"event_id": event_id}

        def callback(controller):
            controller.SetFrameEvent(event_id, True)
            pipe = controller.GetPipelineState()
            out["api"] = str(controller.GetAPIProperties().pipelineType)

            viewports, scissors = [], []
            for i in range(16):
                v = pipe.GetViewport(i)
                if v.width == 0 and v.height == 0:
                    break
                viewports.append([v.x, v.y, v.width, v.height, v.minDepth, v.maxDepth])
                s = pipe.GetScissor(i)
                scissors.append([s.x, s.y, s.width, s.height, s.enabled])
            out["viewports"] = viewports
            out["scissors"] = scissors

            try:
                vk = controller.GetVulkanPipelineState()
                rs = vk.rasterizer
                out["vk_raster"] = {
                    "cull": str(rs.cullMode),
                    "front_ccw": rs.frontCCW,
                    "discard": rs.rasterizerDiscardEnable,
                    "fill": str(rs.fillMode),
                }
                out["vk_blend"] = [
                    {
                        "enabled": b.enabled,
                        "write_mask": b.writeMask,
                        "color": [
                            str(b.colorBlend.source),
                            str(b.colorBlend.destination),
                            str(b.colorBlend.operation),
                        ],
                    }
                    for b in vk.colorBlend.blends
                ]
                ds = vk.depthStencil
                out["vk_depth"] = {
                    "test": ds.depthTestEnable,
                    "write": ds.depthWriteEnable,
                    "stencil": ds.stencilTestEnable,
                }
                ms = vk.multisample
                out["vk_multisample"] = {"samples": ms.rasterSamples, "mask": ms.sampleMask}
                cp = vk.currentPass
                out["vk_render_area"] = [
                    cp.renderArea.x, cp.renderArea.y, cp.renderArea.width, cp.renderArea.height
                ]
                out["vk_framebuffer"] = {
                    "width": cp.framebuffer.width,
                    "height": cp.framebuffer.height,
                    "attachments": [str(a.resource) for a in cp.framebuffer.attachments],
                }
                out["vk_subpass"] = {
                    "index": cp.renderpass.subpass,
                    "color": list(cp.renderpass.colorAttachments),
                    "resolve": list(cp.renderpass.resolveAttachments),
                }
            except Exception as e:
                out["vk_error"] = repr(e)

            try:
                mesh = controller.GetPostVSData(0, 0, rd.MeshDataStage.VSOut)
                postvs = {
                    "num_indices": mesh.numIndices,
                    "topology": str(mesh.topology),
                    "stride": mesh.vertexByteStride,
                }
                if mesh.vertexResourceId != rd.ResourceId.Null() and mesh.vertexByteStride:
                    count = min(max(mesh.numIndices, 3), 64)
                    raw = controller.GetBufferData(
                        mesh.vertexResourceId,
                        mesh.vertexByteOffset,
                        mesh.vertexByteStride * count,
                    )
                    postvs["vertices_b64"] = base64.b64encode(bytes(raw)).decode()
                out["post_vs"] = postvs
            except Exception as e:
                out["post_vs_error"] = repr(e)

        self._invoke(callback)
        return out

    # ------------------------------------------------------------------ #

    def get_shader_bytecode(self, event_id, stage):
        """Raw shader bytecode (SPIR-V for Vulkan) of the bound shader, base64"""
        if not self.ctx.IsCaptureLoaded():
            raise ValueError("No capture loaded")

        out = {"error": None}
        stage_enum = Parsers.parse_stage(stage)

        def callback(controller):
            controller.SetFrameEvent(event_id, True)
            refl = controller.GetPipelineState().GetShaderReflection(stage_enum)
            if refl is None:
                out["error"] = "No %s shader bound" % stage
                return
            out["encoding"] = str(refl.encoding)
            out["entry_point"] = refl.entryPoint
            out["bytecode_b64"] = base64.b64encode(bytes(refl.rawBytes)).decode()

        self._invoke(callback)
        if out["error"]:
            raise ValueError(out["error"])
        del out["error"]
        return out

    # ------------------------------------------------------------------ #

    def replace_shader_and_read(
        self, event_id, stage, source, encoding, read_resource_id, samples=None
    ):
        """
        Compile `source`, replace the shader bound at `stage`, re-run up to `event_id`,
        read `read_resource_id` (mip 0 / slice 0), then remove the replacement.

        encoding: "glsl" (source text) or "spirv" (base64 SPIR-V binary).
        Returns compile log, per-channel stats for 8-bit textures and requested sample pixels.
        """
        if not self.ctx.IsCaptureLoaded():
            raise ValueError("No capture loaded")

        stage_enum = Parsers.parse_stage(stage)
        enc = encoding.lower()
        if enc == "glsl":
            shader_enc = rd.ShaderEncoding.GLSL
            src = source.encode("utf-8")
        elif enc == "spirv":
            shader_enc = rd.ShaderEncoding.SPIRV
            src = base64.b64decode(source)
        else:
            raise ValueError("encoding must be 'glsl' or 'spirv'")

        out = {"error": None}

        def callback(controller):
            controller.SetFrameEvent(event_id, True)
            pipe = controller.GetPipelineState()
            orig = pipe.GetShader(stage_enum)
            if orig == rd.ResourceId.Null():
                out["error"] = "No %s shader bound" % stage
                return
            entry = pipe.GetShaderEntryPoint(stage_enum)
            out["original_shader"] = str(orig)
            out["entry_point"] = entry

            tex_id = Parsers.find_resource_id(controller, read_resource_id)
            if tex_id is None:
                out["error"] = "Resource not found: %s" % read_resource_id
                return
            tex_desc = None
            for t in controller.GetTextures():
                if t.resourceId == tex_id:
                    tex_desc = t
                    break

            new_id, errors = controller.BuildTargetShader(
                entry, shader_enc, src, rd.ShaderCompileFlags(), stage_enum
            )
            out["compile_log"] = errors
            if new_id == rd.ResourceId.Null():
                out["error"] = "Shader compile failed"
                return

            controller.ReplaceResource(orig, new_id)
            try:
                controller.SetFrameEvent(event_id, True)
                data = bytes(controller.GetTextureData(tex_id, rd.Subresource()))
                out["byte_length"] = len(data)

                if tex_desc is not None:
                    width = tex_desc.width
                    out["width"] = width
                    out["height"] = tex_desc.height
                    fmt = tex_desc.format
                    out["format"] = fmt.Name()
                    is_8bit = fmt.compByteWidth == 1 and fmt.compCount == 4
                    if is_8bit and data:
                        stats = {}
                        for c, name in enumerate("rgba"):
                            ch = data[c::4]
                            stats[name] = {
                                "zero": ch.count(0),
                                "full": ch.count(255),
                                "count": len(ch),
                            }
                        out["channel_stats"] = stats
                    if samples:
                        bpp = fmt.compByteWidth * fmt.compCount
                        px = {}
                        for x, y in samples:
                            o = (int(y) * width + int(x)) * bpp
                            px["%d,%d" % (x, y)] = list(data[o:o + bpp])
                        out["samples"] = px
            finally:
                controller.RemoveReplacement(orig)
                controller.FreeTargetResource(new_id)
                controller.SetFrameEvent(event_id, True)

        self._invoke(callback)
        if out["error"]:
            raise ValueError(out["error"])
        del out["error"]
        return out
