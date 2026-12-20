"""Package only standalone reviewed source; never bundle local project data."""
import json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
FILES=[
    'launch_local.py','Start Sadeq Studio.command','اقرأني.txt','export_trash.py',
    'local_layer_renderer.py','voicestudio_bridge.py','creation.py','studio_ui.js',
    'studio_ui.css','motion_bank.py','bank_motion.js','motion_bank_ui.js',
    'motion_bank.css','timeline_ui.js','timeline_geometry.js','media_previews.py',
    'render_runtime.py','layer_geometry.js','editor_history.js','render_settings.py',
    'captions.py','captions_ui.js','timeline_tools.js','build_package.py','AGENTS.md',
    '.gitignore','layers.py','layers.js','layers_ui.js','server.py','app.js',
    'index.html','style.css','caption.cjs','browser_runtime.cjs','start.command',
    'README.md','COPYRIGHT','SOURCE.json','plugin.json','package.json',
    'package-lock.json','requirements.txt','iraqi_review.py','video_library.py',
    'speech_worker.py','requirements-transcription.txt','setup-transcription.command',
    'logo.png','project_memory.py','motion.js','motion.css','motion.cjs',
    'memory_documents.py','hyperframes_bridge.py','voiceover.py','workflow.py',
    'typography.py','video_works.py','setup-hyperframes.command',
    'setup-remotion.command','remotion_bridge.py','speech_edit.py','cutout.py',
    'cutout_worker.py','requirements-cutout.txt','setup-cutout.command',
    # v0.21.0 modules: Split-Plane Hybrid renderer, Apple Vision cutout, Style Packs,
    # Timeline v2, Review Loop, Reference Style Extractor, Export QA, MCP & OTIO
    'export_qa.py','hybrid_renderer.py','mcp_server.py','motion_math.py',
    'otio_export.py','procedural_assets.py','prosody_align.py','review.css',
    'review.html','review.js','review_notes.py','sprite_baker.cjs',
    'style_compiler.py','style_extractor.py','style_packs.py',
    'sync_local_skills.py','timeline_v2.py','vision_cutout.py','vision_cutout.swift',
    'env_loader.py','elevenlabs_client.mjs','elevenlabs_bridge.py',
    'elevenlabs_mcp_config.example.json',
    # v0.22.0-v0.24.0 modules: Fast Reference Link Gateway, Apple Vision OCR,
    # Audio Forensics, Closed-Loop Motion Parity, Global Video Hub & Voice Review
    'vision_ocr.swift','vision_ocr.py','audio_forensics.py','reference_gateway.py',
    'motion_parity.py','video_hub.py','hub.html','hub.css','hub.js',
]
REQUIRED_PACKAGED_PATHS=(
    'vision_ocr.swift','vision_ocr.py','audio_forensics.py','reference_gateway.py',
    'motion_parity.py','test_motion_parity.py','test_v23_upgrades.py',
    'video_hub.py','hub.html','hub.css','hub.js','test_video_hub.py',
    'test_reference_forensics.py','test_reference_gateway.py',
    'env_loader.py','elevenlabs_client.mjs','elevenlabs_bridge.py',
    'elevenlabs_mcp_config.example.json','test_elevenlabs.py',
    'skills/sadeq-studio/references/craft-playbook.md',
    'skills/motion-reconstruct/SKILL.md',
    'skills/motion-reconstruct/agents/openai.yaml',
)
FORBIDDEN_PACKAGED_PREFIXES=('data/','.render-cache/','models/','dist/')
FORBIDDEN_PACKAGED_NAMES={'.env','vision_cutout','vision_ocr'}
def build():
    manifest=json.loads((ROOT/'plugin.json').read_text())
    overlay=json.loads((ROOT/'.codex-plugin/plugin.json').read_text())
    assert manifest['name']=='sadeq-studio'
    assert all(overlay[k]==manifest[k] for k in ['name','version','author'])
    assert overlay['interface']==manifest['extensions']['com.openai']['interface']
    # Legacy development notes are retained locally, not shipped as a duplicate skill.
    skill_files=sorted(p for p in (ROOT/'skills').glob('*/SKILL.md') if p.parent.name!='project-studio')
    if not skill_files: raise ValueError('Package must contain discoverable workflow skills')
    for entry in skill_files:
        if not entry.read_text().startswith('---\nname: '+entry.parent.name+'\n'):
            raise ValueError('Skill folder/frontmatter mismatch: '+entry.parent.name)
        if not (entry.parent/'agents/openai.yaml').is_file():
            raise ValueError('Missing skill discovery metadata: '+entry.parent.name)
    files=[ROOT/n for n in FILES]+list(ROOT.glob('test_*.py'))
    for folder in ['skills','third-party','.codex-plugin','remotion','motion-bank']:
        files.extend(p for p in (ROOT/folder).rglob('*') if p.is_file())
    dist=ROOT/'dist';dist.mkdir(exist_ok=True)
    archive=dist/f"sadeq-studio-{manifest['version']}.zip"
    packaged_rels:set[str]=set()
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(set(files)):
            if p.is_symlink(): raise ValueError('Symlink not allowed in package')
            rel=p.relative_to(ROOT).as_posix()
            if '__pycache__' in p.parts or p.suffix=='.pyc' or 'project-studio' in p.relative_to(ROOT).parts: continue
            if p.name in FORBIDDEN_PACKAGED_NAMES or p.name.startswith('.env.'):
                raise ValueError('Private secret or compiled binary not allowed in package: '+rel)
            if any(rel.startswith(prefix) for prefix in FORBIDDEN_PACKAGED_PREFIXES):
                raise ValueError('Private local directory not allowed in package: '+rel)
            z.write(p,'sadeq-studio/'+rel)
            packaged_rels.add(rel)
    missing_req=[req for req in REQUIRED_PACKAGED_PATHS if req not in packaged_rels]
    if missing_req:
        raise ValueError('Package missing required source/test/doc files: '+', '.join(missing_req))
    print(archive)
    return archive
if __name__=='__main__':build()
