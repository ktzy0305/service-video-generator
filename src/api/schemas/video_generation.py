from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

from domain.video_generation import OpenRouterJob


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssetUrl(StrictModel):
    url: HttpUrl

    @model_validator(mode="after")
    def https_only(self):
        if self.url.scheme != "https":
            raise ValueError("Media must be accessible through a public HTTPS URL")
        return self


class ImageReference(StrictModel):
    type: Literal["image_url"] = "image_url"
    image_url: AssetUrl


class AudioReference(StrictModel):
    type: Literal["audio_url"] = "audio_url"
    audio_url: AssetUrl


class VideoReference(StrictModel):
    type: Literal["video_url"] = "video_url"
    video_url: AssetUrl


class FrameImage(ImageReference):
    frame_type: Literal["first_frame", "last_frame"]


Reference = Annotated[ImageReference | AudioReference | VideoReference, Field(discriminator="type")]


class VideoGenerationRequest(StrictModel):
    prompt: Text
    model: Text | None = None
    duration: int | None = Field(default=None, ge=1)
    resolution: Literal["360p", "480p", "720p", "768p", "1080p", "1K", "2K", "4K"] | None = None
    aspect_ratio: Literal["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3", "21:9", "9:21", "2:1", "5:2"] | None = None
    size: str | None = Field(default=None, pattern=r"^[1-9]\d*x[1-9]\d*$")
    generate_audio: bool | None = None
    seed: int | None = None
    frame_images: list[FrameImage] = Field(default_factory=list, max_length=2)
    input_references: list[Reference] = Field(default_factory=list, max_length=50)
    task: Literal["generate", "edit", "extend"] | None = None

    @model_validator(mode="after")
    def validate_options(self):
        frames = [image.frame_type for image in self.frame_images]
        if len(frames) != len(set(frames)):
            raise ValueError("Each frame_type may appear only once")
        if self.size and (self.resolution or self.aspect_ratio):
            raise ValueError("Use size or resolution/aspect_ratio, not both")
        if self.task in {"edit", "extend"} and not any(ref.type == "video_url" for ref in self.input_references):
            raise ValueError("Editing or extending requires a video reference")
        return self


class VideoJob(OpenRouterJob):
    result_url: str
    content_urls: list[str] = Field(default_factory=list)
