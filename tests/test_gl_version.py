"""Old software OpenGL (GLSL 1.30) gets the same shaders with an older version line."""

from mcsi.gfx.scene import glsl_version


def test_glsl_version_parsing():
    assert glsl_version("1.30") == (1, 30)
    assert glsl_version("1.30 Mesa 11.2.2") < (3, 30)              # Qt's opengl32sw.dll
    assert glsl_version("4.60 NVIDIA") == (4, 60)
    assert glsl_version("OpenGL ES GLSL ES 3.00") == (3, 0)
    assert glsl_version("") == (9, 99)                              # unknown: assume a modern driver


def test_shaders_need_nothing_newer_than_glsl_130():
    from mcsi.gfx import shaders
    for name in dir(shaders):
        src = getattr(shaders, name)
        if isinstance(src, str) and src.lstrip().startswith("#version"):
            assert src.lstrip().startswith("#version 330 core"), name   # the line _compile swaps
            for newer in ("layout(", "floatBitsTo", "intBitsTo", "uintBitsTo"):
                assert newer not in src, f"{name} uses {newer}, which GLSL 1.30 does not have"


def test_quality_steps_down_to_low_then_gives_up():
    from mcsi.gfx import scene
    assert scene.ORDER == ("high", "normal", "low") and all(q in scene.QUALITY for q in scene.ORDER)
    assert scene.QUALITY["low"]["scale"] < scene.QUALITY["normal"]["scale"] < scene.QUALITY["high"]["scale"]
