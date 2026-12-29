"""Pipeline configuration: a YAML file validated into typed settings."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator,
)

from modularcharacter.core.assembly.slots import DEFAULT_SLOTS

PartCategory = Literal["head", "hair", "body", "clothing", "accessory", "unknown"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ConfigError(ValueError):
    """The configuration file is missing, unreadable or invalid."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BlenderConfig(_Section):
    executable: Path | None = Field(
        default=None, description="Blender executable; falls back to BLENDER_BIN, then PATH."
    )
    timeout_seconds: int = Field(default=1800, gt=0)


class InspectionConfig(_Section):
    weld_tolerance: float = Field(default=1e-5, ge=0)
    include_absolute_paths: bool = False


class CategoryRule(_Section):
    match: str = Field(min_length=1, description="Case-insensitive glob, e.g. 'hair*'.")
    category: PartCategory
    subcategory: str | None = Field(
        default=None, min_length=1, description="Refinement such as 'footwear' or 'face'."
    )
    applies_to: Literal["object", "material", "any"] = "any"


class ExtractionConfig(_Section):
    mode: Literal["objects", "materials"] = "objects"
    # blend keeps polygons as they are; glb triangulates and fbx drops the deform flag.
    export_format: Literal["glb", "fbx", "blend"] = "blend"
    tiny_island_polygons: int = Field(default=4, ge=1)
    category_rules: list[CategoryRule] = Field(default_factory=list)


class CompatibilityConfig(_Section):
    require_pose_profile: bool = Field(
        default=True, description="Reject parts whose pose has not been classified or normalized."
    )


class PoseConfig(_Section):
    """Arm angles, in degrees below horizontal, that count as each pose. Uncalibrated."""

    t_pose_max_angle: float = Field(default=15.0, ge=0, le=90)
    a_pose_min_angle: float = Field(default=25.0, ge=0, le=90)
    a_pose_max_angle: float = Field(default=65.0, ge=0, le=90)
    max_side_difference: float = Field(default=10.0, gt=0, le=90)
    max_elbow_bend: float = Field(default=30.0, ge=0, le=180)
    min_confidence: float = Field(default=0.75, ge=0, le=1)
    convert: bool = Field(
        default=True, description=(
            "Turn the arms of a rigged asset in T-pose, or between it and A-pose, into A-pose.")
    )
    target_arm_angle: float = Field(default=45.0, gt=0, lt=90)
    max_edge_stretch: float = Field(
        default=1.5, ge=1, description="Edges that change by a larger factor are judged."
    )
    repair_stray_weights: bool = Field(
        default=False,
        description="When converting, remove arm and leg weights from parts of a mesh that are "
        "nowhere near the limb, such as the sides of an automatically rigged cape.",
    )
    cape_bones: bool = Field(
        default=False,
        description="Give a cape hanging behind the character bone chains "
        "of its own. The skeleton is then no longer the source's.",
    )
    skirt_bones: bool = Field(
        default=False,
        description="Give a skirt around both legs, or a coat open in front, bone chains of its own, "
        "also in an asset already in A-pose. "
        "The skeleton is then no longer the source's.",
    )
    accept_converted: bool = Field(
        default=False,
        description="Let a converted asset whose checks pass count as passed without review.",
    )


class AssemblyConfig(_Section):
    export_format: Literal["glb", "fbx", "blend"] = "blend"
    garment_slots: dict[Name, list[Name]] = Field(
        default_factory=lambda: {slot: list(names) for slot, names in DEFAULT_SLOTS.items()},
        description="Places on the body and the subcategories that take each. A list given "
                    "here replaces the built-in one as a whole.")


class ValidationConfig(_Section):
    """Limits for `validate`. Uncalibrated."""

    weight_sum_tolerance: float = Field(default=1e-3, ge=0)
    follow_tolerance: float = Field(default=1e-4, ge=0)
    bend_degrees: float = Field(default=30.0, gt=0, le=180)
    max_pose_edge_stretch: float = Field(
        default=1.5, ge=1, description="Edges that change by a larger factor are judged."
    )
    intersection_growth_tolerance: float = Field(
        default=0.01, ge=0,
        description="Share by which a crossing's area or reach may exceed the asset's "
                    "baseline and still count as the crossing the asset had.",
    )


class DeformationConfig(_Section):
    """When a change of edge length is damage and not a fold, in pose conversion and
    validation. Fractions of the skeleton's height."""

    max_length_change: float = Field(
        default=0.03, ge=0, description="Largest change of an edge's length anywhere.")
    far_distance: float = Field(
        default=0.25, ge=0, description="Distance from the turned joint that counts as far.")
    max_far_length_change: float = Field(
        default=0.0075, ge=0, description="Largest change of an edge's length far away.")
    max_far_fraction: float = Field(
        default=0.005, ge=0, le=1, description="Share of a mesh's edges that may stretch there.")


class ConversionConfig(_Section):
    """Settings of `convert`. Recorded in every conversion and part of its ID."""

    method: Literal["nearest_surface"] = "nearest_surface"
    max_influences: int = Field(
        default=8, ge=1, description="Bones a vertex may follow; Unreal keeps 8 by default.")
    min_weight: float = Field(
        default=1 / 255, ge=0, lt=1, description="Smaller weights are dropped: one step of a "
                                                 "weight stored in 8 bits.")
    distance_marks: tuple[Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)]] = Field(
        default=(0.02, 0.05), description="Distances from the body, as shares of the height, "
                                          "that choose what a finding says. Uncalibrated.")
    size_ratio_band: float = Field(
        default=1.1, ge=1, description="A scale of this factor or more, or of its inverse or "
                                       "less, is a finding. Uncalibrated.")
    fit_limbs: bool = Field(
        default=False, description="Turn and lengthen the garment between the joints to those "
                                   "of the target before the weights are taken.")

    def recorded(self) -> dict[str, Any]:
        """As a conversion records them. `fit_limbs` is left out where it is off: a setting
        that did nothing would give every conversion there is another ID."""
        settings = self.model_dump(mode="json")
        if not settings["fit_limbs"]:
            del settings["fit_limbs"]
        return settings

    @model_validator(mode="after")
    def _marks_in_order(self) -> ConversionConfig:
        if not self.distance_marks[0] < self.distance_marks[1]:
            raise ValueError("distance_marks: the inner mark has to be below the outer one")
        return self


class ExportConfig(_Section):
    require_validated: bool = Field(
        default=True, description="Export only plans whose validation passed."
    )
    deform_bones_only: bool = Field(
        default=True, description="Leave control and helper bones out of the FBX files."
    )
    mesh_smooth_type: Literal["OFF", "FACE", "EDGE"] = "FACE"


class ShapeKeyRule(_Section):
    match: str = Field(min_length=1, description="Case-insensitive glob on the shape key name.")
    parameter: str = Field(min_length=1, description="Parameter ID from the catalog.")
    direction: Literal["positive", "negative"] = "positive"


class BoneParametersConfig(_Section):
    """Body parameters that move bones of a humanoid rig. Amounts are uncalibrated."""

    enabled: bool = Field(default=False, description="Generate bone-driven parameters.")
    shoulder_width: float = Field(
        default=0.15, ge=0, le=0.5,
        description="How far each shoulder moves at value 1, as a fraction of its distance "
                    "from the centre line. 0 leaves the parameter out.",
    )
    hip_width: float = Field(default=0.15, ge=0, le=0.5)
    max_edge_stretch: float = Field(
        default=2.0, ge=1, description="Largest factor an edge may change length by."
    )
    accept_generated: bool = Field(
        default=False,
        description="Let generated parameters whose checks pass count as passed without review.",
    )


class CustomizationConfig(_Section):
    catalog: Path | None = Field(
        default=None, description="Parameter catalog JSON; the built-in catalog when unset."
    )
    shape_key_rules: list[ShapeKeyRule] = Field(default_factory=list)
    bone_parameters: BoneParametersConfig = Field(default_factory=BoneParametersConfig)
    preview_max_edge_stretch: float = Field(
        default=2.0, ge=1,
        description="A preset that changes an edge's length by more than this needs review.",
    )


class PipelineConfig(_Section):
    output_root: Path = Path("data/output")
    blender: BlenderConfig = Field(default_factory=BlenderConfig)
    inspection: InspectionConfig = Field(default_factory=InspectionConfig)
    extraction: ExtractionConfig = Field(default_factory=ExtractionConfig)
    pose: PoseConfig = Field(default_factory=PoseConfig)
    compatibility: CompatibilityConfig = Field(default_factory=CompatibilityConfig)
    conversion: ConversionConfig = Field(default_factory=ConversionConfig)
    assembly: AssemblyConfig = Field(default_factory=AssemblyConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    deformation: DeformationConfig = Field(default_factory=DeformationConfig)
    export: ExportConfig = Field(default_factory=ExportConfig)
    customization: CustomizationConfig = Field(default_factory=CustomizationConfig)


def parse_config(data: object) -> PipelineConfig:
    """Validate already-loaded configuration data. None means all defaults."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError("Configuration must be a mapping of settings.")
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(
            ".".join(str(part) for part in item["loc"]) + ": " + item["msg"]
            for item in error.errors()
        )
        raise ConfigError("Invalid configuration: " + problems) from error


def load_config(path: Path | None) -> PipelineConfig:
    """Load a YAML configuration file. Without a path, return the defaults."""
    if path is None:
        return PipelineConfig()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"Cannot read configuration file {path}: {error}") from error
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ConfigError(f"Configuration file {path} is not valid YAML: {error}") from error
    return parse_config(data)
