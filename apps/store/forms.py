from django import forms

from apps.inventory.models import Brand
from apps.inventory.validators import validate_image_file

from . import shortcuts
from .models import QueueVideo, ShopBanner, ShopBrand, ShopPaymentOption, StoreSettings
from .video import validate_video_file, youtube_id

SHORTCUT_PREFIX = "shortcut_"


class StoreSettingsForm(forms.ModelForm):
    remove_icon = forms.BooleanField(
        required=False,
        label="Use the default icon",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = StoreSettings
        fields = ["merchant_name", "icon", "max_manual_discount_percent"]
        labels = {"merchant_name": "Merchant Name", "icon": "Store Icon"}
        help_texts = {"max_manual_discount_percent": ""}
        widgets = {
            "merchant_name": forms.TextInput(attrs={"class": "form-control"}),
            "icon": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "max_manual_discount_percent": forms.NumberInput(attrs={"class": "form-control", "min": 0, "max": 100, "step": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._old_icon_name = self.instance.icon.name if self.instance.icon else ""
        self.fields["max_manual_discount_percent"].required = False
        current = shortcuts.resolve(self.instance.pos_shortcuts)
        choices = [("", "— Off —")] + [(key, key) for key in shortcuts.KEYS]
        for action, label, default in shortcuts.ACTIONS:
            self.fields[SHORTCUT_PREFIX + action] = forms.ChoiceField(
                label=label,
                choices=choices,
                required=False,
                initial=current[action],
                help_text=f"Default: {default}",
                widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
            )

    def shortcut_fields(self):
        return [self[SHORTCUT_PREFIX + action] for action, _, _ in shortcuts.ACTIONS]

    def clean(self):
        cleaned = super().clean()
        used = {}
        for action, label, _ in shortcuts.ACTIONS:
            key = cleaned.get(SHORTCUT_PREFIX + action, "")
            if not key:
                continue
            if key in used:
                self.add_error(
                    SHORTCUT_PREFIX + action,
                    f"{key} is already used for “{used[key]}”. Each key can do only one thing.",
                )
            else:
                used[key] = label
        return cleaned

    def clean_max_manual_discount_percent(self):
        value = self.cleaned_data.get("max_manual_discount_percent")
        # Left blank: keep the current cap.
        return self.instance.max_manual_discount_percent if value is None else value

    def clean_merchant_name(self):
        name = " ".join(self.cleaned_data["merchant_name"].split())
        if not name:
            raise forms.ValidationError("Merchant name is required.")
        return name

    def clean_icon(self):
        icon = self.cleaned_data.get("icon")
        # Only validate a new upload, not the file already saved.
        if icon and icon.name != self._old_icon_name:
            validate_image_file(icon)
        return icon

    def save(self, commit=True):
        settings_obj = super().save(commit=False)
        new_upload = "icon" in self.changed_data and self.cleaned_data.get("icon")
        if self.cleaned_data.get("remove_icon") and not new_upload:
            settings_obj.icon = ""
        # A field missing from the submitted form keeps its current key.
        current = shortcuts.resolve(self.instance.pos_shortcuts)
        settings_obj.pos_shortcuts = {
            action: self.cleaned_data.get(SHORTCUT_PREFIX + action, "")
            if SHORTCUT_PREFIX + action in self.data
            else current[action]
            for action, _, _ in shortcuts.ACTIONS
        }
        if commit:
            settings_obj.save()
            # Delete the replaced/removed file so old icons don't pile up.
            if self._old_icon_name and settings_obj.icon.name != self._old_icon_name:
                settings_obj.icon.storage.delete(self._old_icon_name)
        return settings_obj


class ShopPageForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = ["shop_page_size"]
        widgets = {"shop_page_size": forms.NumberInput(attrs={"class": "form-control", "min": 8, "max": 96})}


class ShopPricesForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = ["shop_show_prices"]
        widgets = {"shop_show_prices": forms.CheckboxInput(attrs={"class": "form-check-input"})}


class ShopBannerForm(forms.ModelForm):
    class Meta:
        model = ShopBanner
        fields = ["image", "title", "subtitle", "button_text", "brand", "link", "sort_order", "is_active"]
        widgets = {
            "image": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Rainy season sale"}),
            "subtitle": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Up to 20% off wiper blades"}),
            "button_text": forms.TextInput(attrs={"class": "form-control"}),
            "brand": forms.Select(attrs={"class": "form-select"}),
            "link": forms.URLInput(attrs={"class": "form-control", "placeholder": "https://..."}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].validators.append(validate_image_file)
        self.fields["brand"].queryset = Brand.objects.filter(is_active=True).order_by("name")
        self.fields["brand"].empty_label = "— No brand —"
        self.fields["sort_order"].help_text = "Lower numbers show first."

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("button_text") and not (cleaned.get("brand") or cleaned.get("link")):
            self.add_error("button_text", "Pick a brand or enter a web address for the button.")
        return cleaned


class ShopBrandForm(forms.ModelForm):
    class Meta:
        model = ShopBrand
        fields = ["brand", "logo", "sort_order"]
        widgets = {
            "brand": forms.Select(attrs={"class": "form-select"}),
            "logo": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["logo"].validators.append(validate_image_file)
        shown = ShopBrand.objects.exclude(pk=self.instance.pk).values_list("brand_id", flat=True)
        self.fields["brand"].queryset = Brand.objects.filter(is_active=True).exclude(pk__in=shown).order_by("name")
        self.fields["brand"].empty_label = "— Choose a brand —"


class ShopPaymentOptionForm(forms.ModelForm):
    class Meta:
        model = ShopPaymentOption
        fields = ["name", "logo", "details", "sort_order", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. GCash"}),
            "logo": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"}),
            "details": forms.TextInput(attrs={"class": "form-control"}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["logo"].validators.append(validate_image_file)


class QueueVideoForm(forms.ModelForm):
    class Meta:
        model = QueueVideo
        fields = ["title", "video", "youtube_url", "sort_order", "is_active"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. New arrivals"}),
            "video": forms.FileInput(attrs={"class": "form-control", "accept": "video/mp4,video/webm,video/ogg"}),
            "youtube_url": forms.URLInput(attrs={"class": "form-control", "placeholder": "https://www.youtube.com/watch?v=..."}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "min": 0}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["video"].validators.append(validate_video_file)

    def clean(self):
        cleaned = super().clean()
        new_upload = bool(self.files.get(self.add_prefix("video")))
        has_file = bool(cleaned.get("video"))
        url = cleaned.get("youtube_url")
        if url and not youtube_id(url):
            self.add_error("youtube_url", "This is not a YouTube video link.")
        elif new_upload and url:
            self.add_error("youtube_url", "Use either a video file or a YouTube link, not both.")
        elif not has_file and not url:
            self.add_error("video", "Upload a video file or paste a YouTube link.")
        if new_upload:
            cleaned["youtube_url"] = ""  # a new file replaces an old link
        return cleaned

    def _post_clean(self):
        super()._post_clean()
        if not self.files.get(self.add_prefix("video")) and self.cleaned_data.get("youtube_url"):
            self.instance.video = ""  # a link replaces an old file (the view deletes it)


class ShopQRForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = ["shop_public_url", "qr_caption"]
        widgets = {
            "shop_public_url": forms.URLInput(attrs={"class": "form-control", "placeholder": "e.g. http://192.168.1.10:8000/"}),
            "qr_caption": forms.TextInput(attrs={"class": "form-control"}),
        }

    def clean_shop_public_url(self):
        url = self.cleaned_data["shop_public_url"].strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise forms.ValidationError("Start the address with http:// or https://")
        return url


class QueueVideoSoundForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = ["queue_video_sound"]
        widgets = {"queue_video_sound": forms.CheckboxInput(attrs={"class": "form-check-input"})}


class BackupSettingsForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = ["backup_auto", "backup_keep", "backup_copy_dir"]
        widgets = {
            "backup_auto": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "backup_keep": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 365}),
            "backup_copy_dir": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. D:\Rubix Backups"}),
        }

    def clean_backup_copy_dir(self):
        import os
        from pathlib import Path

        value = self.cleaned_data["backup_copy_dir"].strip()
        if not value:
            return ""
        path = Path(value)
        if not path.is_absolute():
            raise forms.ValidationError("Enter a full folder path, like D:\Rubix Backups.")
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise forms.ValidationError(f"This folder can't be used: {exc.strerror or exc}")
        if not os.access(path, os.W_OK):
            raise forms.ValidationError("The system can't write to this folder.")
        return str(path)
