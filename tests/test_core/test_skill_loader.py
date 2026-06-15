import json

import omniclaw.core.skill_loader as skill_loader
import omniclaw.core.tools.sandbox_tools as sandbox_tools


def _write_skill(
    root,
    *,
    manifest=None,
    description="sample skill",
    body="",
):
    skill_dir = root / "sample"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"name: sample\ndescription: {description}\n\n{body}",
        encoding="utf-8",
    )
    if manifest is not None:
        (skill_dir / "skill.json").write_text(
            json.dumps(manifest),
            encoding="utf-8",
        )


def test_manifest_skill_accepts_only_declared_arguments(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    office_dir = tmp_path / "office"
    office_dir.mkdir()
    _write_skill(skills_dir, manifest={
        "entrypoint": ["echo", "{message}"],
        "permissions": ["shell.read_only"],
        "parameters": {
            "message": {"required": True, "description": "text"},
        },
    })
    monkeypatch.setattr(skill_loader, "SKILLS_DIR", str(skills_dir))
    monkeypatch.setattr(sandbox_tools, "OFFICE_DIR", str(office_dir))
    loader = skill_loader.LazySkillLoader()

    tool = loader.get_all_tools()[0]
    result = tool.invoke({
        "mode": "run",
        "arguments": {"message": "hello"},
    })

    assert "hello" in result
    assert "退出码" in result


def test_manifest_skill_rejects_unknown_permission(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    _write_skill(skills_dir, manifest={
        "entrypoint": ["echo", "hello"],
        "permissions": ["process.execute"],
        "parameters": {},
    })
    monkeypatch.setattr(skill_loader, "SKILLS_DIR", str(skills_dir))
    loader = skill_loader.LazySkillLoader()

    assert loader.get_all_tools() == []


def test_legacy_skill_run_is_disabled_by_default(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    _write_skill(skills_dir)
    monkeypatch.setattr(skill_loader, "SKILLS_DIR", str(skills_dir))
    monkeypatch.delenv("OMNICLAW_ALLOW_LEGACY_SKILL_RUN", raising=False)
    loader = skill_loader.LazySkillLoader()

    tool = loader.get_all_tools()[0]
    result = tool.invoke({"mode": "run"})

    assert "自由 command 执行已默认禁用" in result
    assert "command" not in tool.args


def test_skill_description_routes_before_help_discloses_full_content(
    tmp_path,
    monkeypatch,
):
    skills_dir = tmp_path / "skills"
    description = "用于匹配特定用户请求"
    body = "只有调用 help 后才应披露的完整操作步骤"
    _write_skill(
        skills_dir,
        description=description,
        body=body,
    )
    monkeypatch.setattr(skill_loader, "SKILLS_DIR", str(skills_dir))
    loader = skill_loader.LazySkillLoader()

    tool = loader.get_all_tools()[0]

    assert description in tool.description
    assert body not in tool.description

    help_result = tool.invoke({"mode": "help"})

    assert description in help_result
    assert body in help_result
