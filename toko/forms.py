from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
import re
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone
from decimal import Decimal

from .models import (
    Produk, TitipJual, InquiryC2C, SerahTerimaUnit, ChecklistInspeksiC2C,
    BookingCekUnit,
    KategoriArtikel, Artikel, HalamanWebsite, HeroSlide, Mitra,
    PengaturanWebsite, PesananPembelian, PengaturanPembelian, RekeningPembayaran,
    RINGKASAN_INSPEKSI_DEFAULT_LEGACY,
    normalisasi_whatsapp, validasi_whatsapp,
)

User = get_user_model()


class LoginForm(forms.Form):
    """
    Form login fleksibel: mendukung autentikasi via Username atau Alamat Email.
    """
    username_or_email = forms.CharField(
        label="Username atau Email",
        max_length=254,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'nama@email.com atau username',
            'autocomplete': 'username',
            'autofocus': True,
        })
    )
    password = forms.CharField(
        label="Kata Sandi",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Masukkan kata sandi Anda',
            'autocomplete': 'current-password',
        })
    )

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop('request', None)
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        username_or_email = cleaned_data.get('username_or_email')
        password = cleaned_data.get('password')

        if username_or_email and password:
            # 1. Cari user berdasarkan email atau username
            user_obj = None
            if '@' in username_or_email:
                user_obj = User.objects.filter(email__iexact=username_or_email).first()
            if not user_obj:
                user_obj = User.objects.filter(username__iexact=username_or_email).first()

            if user_obj:
                # Otentikasi dengan username asli user
                self.user_cache = authenticate(
                    self.request,
                    username=user_obj.username,
                    password=password
                )
            else:
                self.user_cache = None

            if self.user_cache is None:
                raise ValidationError(
                    "Username/Email atau kata sandi yang Anda masukkan salah. Silakan periksa kembali.",
                    code='invalid_login'
                )
            else:
                if not self.user_cache.is_active:
                    raise ValidationError(
                        "Akun Anda sedang dinonaktifkan. Silakan hubungi tim Customer Service MBG.",
                        code='inactive'
                    )

        return cleaned_data

    def get_user(self):
        return self.user_cache


class RegisterForm(forms.Form):
    """
    Form pendaftaran akun baru pelanggan MBG dengan validasi lengkap.
    """
    nama_lengkap = forms.CharField(
        label="Nama Lengkap",
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Contoh: Andi Muhammad Pratama',
            'autocomplete': 'name',
            'autofocus': True,
        })
    )
    username = forms.CharField(
        label="Username",
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Contoh: andipratama',
            'autocomplete': 'username',
        })
    )
    email = forms.EmailField(
        label="Alamat Email",
        widget=forms.EmailInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'nama@email.com',
            'autocomplete': 'email',
        })
    )
    no_whatsapp = forms.CharField(
        label="Nomor WhatsApp / HP",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Contoh: 081234567890',
            'autocomplete': 'tel',
        })
    )
    password = forms.CharField(
        label="Kata Sandi",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Minimal 8 karakter',
            'autocomplete': 'new-password',
        })
    )
    password_confirm = forms.CharField(
        label="Konfirmasi Kata Sandi",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Ulangi kata sandi Anda',
            'autocomplete': 'new-password',
        })
    )

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if not re.match(r'^[a-zA-Z0-9_.-]+$', username):
            raise ValidationError(
                "Username hanya boleh terdiri dari huruf, angka, titik, strip (-), dan underscore (_)."
            )
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError(
                "Username ini sudah terdaftar. Silakan pilih username yang lain."
            )
        return username

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(
                "Alamat email ini sudah terdaftar. Silakan gunakan email lain atau langsung masuk."
            )
        return email

    def clean_no_whatsapp(self):
        no_wa = self.cleaned_data.get('no_whatsapp', '').strip()
        if no_wa:
            digits = re.sub(r'[^\d+]', '', no_wa)
            if len(digits) < 9 or len(digits) > 16:
                raise ValidationError("Nomor telepon/WhatsApp tidak valid (minimal 9 digit, maksimal 16 digit).")
            return digits
        return no_wa

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        password_confirm = cleaned_data.get('password_confirm')

        if password and password_confirm:
            if password != password_confirm:
                self.add_error('password_confirm', "Konfirmasi kata sandi tidak cocok dengan kata sandi.")
            else:
                # Validasi kekuatan password Django
                try:
                    validate_password(password)
                except ValidationError as error:
                    self.add_error('password', error)

        return cleaned_data

    def save(self, commit=True):
        nama = self.cleaned_data.get('nama_lengkap', '').strip()
        parts = nama.split(' ', 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ''

        user = User(
            username=self.cleaned_data.get('username'),
            email=self.cleaned_data.get('email'),
            first_name=first_name,
            last_name=last_name,
            no_whatsapp=self.cleaned_data.get('no_whatsapp'),
            is_staff=False,
            is_superuser=False,
            is_active=True,
        )
        user.set_password(self.cleaned_data.get('password'))

        if commit:
            user.save()
        return user


class UserProfileForm(forms.ModelForm):
    """
    Form pembaruan data profil untuk pengguna biasa (Customer).
    Aman: tidak mengekspos field administratif (is_staff, is_superuser, groups).
    """
    FOTO_MAKS_BYTE = 2 * 1024 * 1024  # 2 MB
    # Format hasil deteksi Pillow -> ekstensi file yang disimpan
    FOTO_EKSTENSI = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}

    hapus_foto = forms.BooleanField(
        required=False,
        label='Hapus foto profil saat ini',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model = User
        fields = ['foto_profil', 'first_name', 'last_name', 'email', 'no_whatsapp', 'alamat']
        labels = {
            'first_name': 'Nama Depan',
            'last_name': 'Nama Belakang',
            'email': 'Alamat Email',
            'no_whatsapp': 'Nomor WhatsApp / HP',
            'alamat': 'Alamat Domisili',
            'foto_profil': 'Foto Profil',
        }
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nama depan'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nama belakang'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'nama@email.com'}),
            'no_whatsapp': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contoh: 081234567890'}),
            'alamat': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Alamat lengkap di Makassar atau sekitarnya'}),
            'foto_profil': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Catat nama file lama: saat validasi, instance langsung diisi file baru,
        # sehingga file lama perlu diingat untuk dihapus dari storage setelah simpan.
        self._foto_lama = (
            self.instance.foto_profil.name
            if self.instance.pk and self.instance.foto_profil
            else None
        )

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip().lower()
        if not email:
            raise ValidationError("Email wajib diisi.")
        existing = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if existing.exists():
            raise ValidationError("Email ini sudah digunakan oleh akun lain.")
        return email

    def clean_no_whatsapp(self):
        # Field model ini boleh NULL, jadi isian kosong dibersihkan Django menjadi None
        # (bukan string kosong). "or ''" mencegah error pada .strip().
        no_wa = (self.cleaned_data.get('no_whatsapp') or '').strip()
        if no_wa:
            digits = re.sub(r'[^\d+]', '', no_wa)
            if len(digits) < 9 or len(digits) > 16:
                raise ValidationError("Nomor telepon/WhatsApp tidak valid.")
            return digits
        return no_wa

    def clean_foto_profil(self):
        foto = self.cleaned_data.get('foto_profil')

        # Hanya validasi unggahan baru; jika tidak ada unggahan, nilai lama dibiarkan.
        if isinstance(foto, UploadedFile):
            if foto.size > self.FOTO_MAKS_BYTE:
                raise ValidationError("Ukuran foto terlalu besar. Maksimal 2 MB.")

            # forms.ImageField sudah memastikan file benar-benar gambar (via Pillow);
            # format asli gambar yang menentukan boleh/tidaknya, bukan nama file.
            format_gambar = foto.image.format
            if format_gambar not in self.FOTO_EKSTENSI:
                raise ValidationError("Format foto harus JPG, PNG, atau WEBP.")

            # Samakan ekstensi dengan format asli agar nama file tidak menyesatkan.
            foto.name = f"foto.{self.FOTO_EKSTENSI[format_gambar]}"
        return foto

    def save(self, commit=True):
        user = super().save(commit=False)

        ada_foto_baru = isinstance(self.cleaned_data.get('foto_profil'), UploadedFile)
        if self.cleaned_data.get('hapus_foto') and not ada_foto_baru:
            user.foto_profil = None

        if commit:
            user.save()
            # Bersihkan file lama dari storage jika sudah diganti atau dihapus.
            nama_sekarang = user.foto_profil.name if user.foto_profil else None
            if self._foto_lama and self._foto_lama != nama_sekarang:
                user.foto_profil.storage.delete(self._foto_lama)
        return user


class AdminProfileForm(forms.ModelForm):
    """
    Form pembaruan data profil untuk administrator MBG.
    """
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'no_whatsapp', 'alamat']
        labels = {
            'first_name': 'Nama Depan',
            'last_name': 'Nama Belakang',
            'email': 'Alamat Email',
            'no_whatsapp': 'Nomor WhatsApp Admin',
            'alamat': 'Catatan / Alamat Operasional',
        }
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nama depan'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nama belakang'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'admin@mbgmakassar.com'}),
            'no_whatsapp': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '08xxxxxxxxxx'}),
            'alamat': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Alamat operasional atau kantor cabang'}),
        }

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip().lower()
        if not email:
            raise ValidationError("Email wajib diisi.")
        existing = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if existing.exists():
            raise ValidationError("Email ini sudah digunakan oleh akun lain.")
        return email


class AdminUserForm(forms.ModelForm):
    """Create and edit users without exposing staff or superuser privilege flags."""
    groups = forms.ModelMultipleChoiceField(
        queryset=Group.objects.none(),
        required=False,
        label='Group',
        widget=forms.SelectMultiple(attrs={'class': 'form-select', 'size': 5}),
    )
    password1 = forms.CharField(
        label='Kata sandi',
        required=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
    )
    password2 = forms.CharField(
        label='Ulangi kata sandi',
        required=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
    )

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'is_active', 'groups']
        labels = {
            'username': 'Username',
            'first_name': 'Nama depan',
            'last_name': 'Nama belakang',
            'email': 'Email',
            'is_active': 'Akun aktif',
        }
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'username'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'autocomplete': 'email'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, can_manage_groups=False, actor=None, **kwargs):
        self.can_manage_groups = can_manage_groups
        self.actor = actor
        super().__init__(*args, **kwargs)
        self.fields['groups'].queryset = Group.objects.order_by('name')
        if not can_manage_groups:
            self.fields.pop('groups')
        if self.instance.pk:
            self.fields.pop('password1')
            self.fields.pop('password2')
        else:
            self.fields['password1'].required = True
            self.fields['password2'].required = True

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get('password1')
        password2 = cleaned_data.get('password2')
        if password1 or password2:
            if password1 != password2:
                self.add_error('password2', 'Konfirmasi kata sandi tidak cocok.')
            elif password1:
                try:
                    validate_password(password1, self.instance)
                except ValidationError as error:
                    self.add_error('password1', error)
        return cleaned_data

    def clean_is_active(self):
        is_active = self.cleaned_data['is_active']
        if (
            self.instance.pk
            and self.instance.is_active
            and not is_active
            and self.actor
            and self.actor.pk == self.instance.pk
        ):
            raise ValidationError('Anda tidak dapat menonaktifkan akun yang sedang digunakan.')
        if (
            self.instance.pk
            and self.instance.is_active
            and not is_active
            and self.instance.is_superuser
            and User.objects.filter(is_active=True, is_superuser=True).exclude(pk=self.instance.pk).count() == 0
        ):
            raise ValidationError('Akun superuser aktif terakhir tidak dapat dinonaktifkan.')
        return is_active

    def save(self, commit=True):
        user = super().save(commit=False)
        if not self.instance.pk:
            user.set_password(self.cleaned_data['password1'])
        if commit:
            user.save()
            self.save_m2m()
        return user


class UbahPasswordForm(PasswordChangeForm):
    """
    Form ubah kata sandi dengan styling Bootstrap dan pesan berbahasa Indonesia.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_password'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Masukkan kata sandi lama Anda',
            'autocomplete': 'current-password',
        })
        self.fields['old_password'].label = 'Kata Sandi Saat Ini'
        
        self.fields['new_password1'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Minimal 8 karakter unik',
            'autocomplete': 'new-password',
        })
        self.fields['new_password1'].label = 'Kata Sandi Baru'
        
        self.fields['new_password2'].widget.attrs.update({
            'class': 'form-control',
            'placeholder': 'Ulangi kata sandi baru Anda',
            'autocomplete': 'new-password',
        })
        self.fields['new_password2'].label = 'Konfirmasi Kata Sandi Baru'

# ═══════════════════════════════════════════════════════════════════
# KATALOG MOBIL — FORM PANEL ADMIN
# ═══════════════════════════════════════════════════════════════════

FOTO_MOBIL_MAKS_BYTE = 5 * 1024 * 1024  # 5 MB per foto
FAVICON_MAKS_BYTE = 1 * 1024 * 1024   # favicon cukup kecil; maksimal 1 MB
FOTO_MOBIL_EKSTENSI = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}


def validasi_foto_mobil(foto):
    """
    Validasi unggahan foto mobil (utama maupun galeri):
    ukuran maksimal 5 MB, format asli harus JPG/PNG/WEBP (dicek lewat Pillow,
    bukan dari nama file), dan nama file diganti acak agar aman & tidak bentrok.
    Mengembalikan file yang sama; melempar ValidationError jika tidak valid.
    """
    if not isinstance(foto, UploadedFile):
        return foto
    if foto.size > FOTO_MOBIL_MAKS_BYTE:
        raise ValidationError("Ukuran foto terlalu besar. Maksimal 5 MB per foto.")
    try:
        from PIL import Image
        foto.seek(0)
        gambar = Image.open(foto)
        format_gambar = gambar.format
        gambar.verify()
        foto.seek(0)
    except Exception:
        raise ValidationError("File bukan gambar yang valid.")
    if format_gambar not in FOTO_MOBIL_EKSTENSI:
        raise ValidationError("Format foto harus JPG, PNG, atau WEBP.")
    foto.name = f"{uuid.uuid4().hex}.{FOTO_MOBIL_EKSTENSI[format_gambar]}"
    return foto


FOTO_TITIP_JUAL_MAKS_BYTE = 5 * 1024 * 1024
DOKUMEN_TITIP_JUAL_MAKS_BYTE = 10 * 1024 * 1024
FOTO_TITIP_JUAL_EKSTENSI = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}


def validasi_foto_titip_jual(foto):
    if not isinstance(foto, UploadedFile):
        return foto
    if foto.size > FOTO_TITIP_JUAL_MAKS_BYTE:
        raise ValidationError("Ukuran foto maksimal 5 MB per file.")
    try:
        foto.seek(0)
        gambar = Image.open(foto)
        format_gambar = gambar.format
        gambar.verify()
        foto.seek(0)
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValidationError("File bukan gambar yang valid.")
    if format_gambar not in FOTO_TITIP_JUAL_EKSTENSI:
        raise ValidationError("Format foto harus JPG, PNG, atau WEBP.")
    foto.name = f"{uuid.uuid4().hex}.{FOTO_TITIP_JUAL_EKSTENSI[format_gambar]}"
    return foto


def validasi_dokumen_titip_jual(berkas):
    if not isinstance(berkas, UploadedFile):
        return berkas
    if berkas.size > DOKUMEN_TITIP_JUAL_MAKS_BYTE:
        raise ValidationError("Ukuran dokumen maksimal 10 MB.")

    ekstensi = Path(berkas.name).suffix.lower()
    berkas.seek(0)
    signature = berkas.read(8)
    berkas.seek(0)
    if ekstensi == '.pdf' and signature.startswith(b'%PDF-'):
        format_file = 'pdf'
    else:
        try:
            gambar = Image.open(berkas)
            format_gambar = gambar.format
            gambar.verify()
            berkas.seek(0)
        except (UnidentifiedImageError, OSError, ValueError):
            raise ValidationError("Dokumen harus PDF, JPG, PNG, atau WEBP yang valid.")
        if format_gambar not in FOTO_TITIP_JUAL_EKSTENSI:
            raise ValidationError("Dokumen harus PDF, JPG, PNG, atau WEBP.")
        format_file = FOTO_TITIP_JUAL_EKSTENSI[format_gambar]

    berkas.name = f"{uuid.uuid4().hex}.{format_file}"
    return berkas


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFilesField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if not data:
            return []
        if not isinstance(data, (list, tuple)):
            data = [data]
        return [super().clean(berkas, initial=None) for berkas in data]


class PengajuanTitipJualForm(forms.ModelForm):
    FOTO_WAJIB_FIELDS = {
        'foto_depan': 'depan',
        'foto_belakang': 'belakang',
        'foto_samping_kiri': 'samping_kiri',
        'foto_samping_kanan': 'samping_kanan',
        'foto_ruang_mesin': 'ruang_mesin',
    }

    foto_depan = forms.ImageField(required=False, label='Tampak depan')
    foto_belakang = forms.ImageField(required=False, label='Tampak belakang')
    foto_samping_kiri = forms.ImageField(required=False, label='Samping kiri')
    foto_samping_kanan = forms.ImageField(required=False, label='Samping kanan')
    foto_ruang_mesin = forms.ImageField(required=False, label='Ruang mesin')
    foto_tambahan = MultipleFilesField(
        required=False,
        label='Foto tambahan',
        help_text='Maksimal 10 foto tambahan, masing-masing maksimal 5 MB.',
    )
    dokumen_stnk = forms.FileField(required=False, label='STNK')
    dokumen_bpkb = forms.FileField(required=False, label='BPKB')
    dokumen_ktp = forms.FileField(required=False, label='Identitas pemilik')
    plat_nomor = forms.CharField(required=True, label='Nomor polisi')

    class Meta:
        model = TitipJual
        fields = [
            'nama_pemilik', 'no_whatsapp', 'email', 'merek', 'model', 'tahun',
            'transmisi', 'warna', 'plat_nomor', 'jarak_tempuh', 'harga_harapan',
            'kondisi_eksterior',
        ]
        labels = {
            'nama_pemilik': 'Nama pemilik',
            'no_whatsapp': 'Nomor WhatsApp',
            'email': 'Alamat email',
            'merek': 'Merek',
            'model': 'Model',
            'tahun': 'Tahun',
            'transmisi': 'Transmisi',
            'warna': 'Warna',
            'plat_nomor': 'Nomor polisi',
            'jarak_tempuh': 'Kilometer',
            'harga_harapan': 'Harga yang diharapkan (Rp)',
            'kondisi_eksterior': 'Deskripsi kondisi kendaraan',
        }
        widgets = {
            'nama_pemilik': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'name'}),
            'no_whatsapp': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'tel'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'autocomplete': 'email'}),
            'merek': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
            'model': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
            'tahun': forms.NumberInput(attrs={'class': 'form-control', 'min': 1980}),
            'transmisi': forms.Select(attrs={'class': 'form-select'}),
            'warna': forms.TextInput(attrs={'class': 'form-control'}),
            'plat_nomor': forms.TextInput(attrs={'class': 'form-control'}),
            'jarak_tempuh': forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
            'harga_harapan': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'step': 100000}),
            'kondisi_eksterior': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        for field_name in self.FOTO_WAJIB_FIELDS:
            self.fields[field_name].widget.attrs.update({
                'class': 'form-control foto-wajib-input',
                'accept': 'image/jpeg,image/png,image/webp',
                'data-preview-target': f'preview-{field_name}',
            })
            if self.instance.pk:
                self.fields[field_name].required = not self.instance.galeri_foto.filter(
                    jenis_foto=self.FOTO_WAJIB_FIELDS[field_name]
                ).exists()
            else:
                self.fields[field_name].required = True

        self.fields['foto_tambahan'].widget.attrs.update({
            'class': 'form-control',
            'accept': 'image/jpeg,image/png,image/webp',
        })
        for field_name in ('dokumen_stnk', 'dokumen_bpkb', 'dokumen_ktp'):
            self.fields[field_name].widget.attrs.update({
                'class': 'form-control',
                'accept': '.pdf,image/jpeg,image/png,image/webp',
            })

        if self.user and not self.instance.pk:
            self.initial.setdefault('nama_pemilik', self.user.get_full_name() or self.user.username)
            self.initial.setdefault('no_whatsapp', self.user.no_whatsapp or '')
            self.initial.setdefault('email', self.user.email or '')

    def clean_tahun(self):
        tahun = self.cleaned_data['tahun']
        batas = timezone.localdate().year + 1
        if not 1980 <= tahun <= batas:
            raise ValidationError(f"Tahun harus antara 1980 dan {batas}.")
        return tahun

    def clean_jarak_tempuh(self):
        kilometer = self.cleaned_data['jarak_tempuh']
        if not 0 <= kilometer <= 2_000_000:
            raise ValidationError("Kilometer harus antara 0 dan 2.000.000.")
        return kilometer

    def clean_harga_harapan(self):
        harga = self.cleaned_data['harga_harapan']
        if harga <= 0:
            raise ValidationError("Harga yang diharapkan harus lebih besar dari 0.")
        return harga

    def clean_no_whatsapp(self):
        nomor = normalisasi_whatsapp(self.cleaned_data.get('no_whatsapp'))
        validasi_whatsapp(nomor)
        return nomor

    def clean_plat_nomor(self):
        return ' '.join((self.cleaned_data.get('plat_nomor') or '').upper().split())

    def clean_kondisi_eksterior(self):
        kondisi = ' '.join((self.cleaned_data.get('kondisi_eksterior') or '').split())
        if not kondisi:
            raise ValidationError("Deskripsi kondisi kendaraan wajib diisi.")
        return kondisi

    def clean_foto_tambahan(self):
        foto_list = self.cleaned_data.get('foto_tambahan', [])
        foto_lama = (
            self.instance.galeri_foto.filter(jenis_foto='tambahan').count()
            if self.instance.pk else 0
        )
        if foto_lama + len(foto_list) > 10:
            raise ValidationError("Maksimal 10 foto tambahan.")
        return [validasi_foto_titip_jual(foto) for foto in foto_list]

    def clean(self):
        data = super().clean()
        for field_name in self.FOTO_WAJIB_FIELDS:
            foto = data.get(field_name)
            if foto:
                try:
                    data[field_name] = validasi_foto_titip_jual(foto)
                except ValidationError as error:
                    self.add_error(field_name, error)
        for field_name in ('dokumen_stnk', 'dokumen_bpkb', 'dokumen_ktp'):
            berkas = data.get(field_name)
            if berkas:
                try:
                    data[field_name] = validasi_dokumen_titip_jual(berkas)
                except ValidationError as error:
                    self.add_error(field_name, error)
        return data


class HasilInspeksiC2CForm(forms.Form):
    catatan = forms.CharField(
        required=False,
        label='Catatan pemeriksaan',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )
    harga_rekomendasi = forms.DecimalField(
        required=False,
        max_digits=12,
        decimal_places=0,
        min_value=1,
        label='Rekomendasi harga (Rp)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
    )

    def __init__(self, *args, **kwargs):
        self.poin_inspeksi = kwargs.pop('poin_inspeksi', None)
        super().__init__(*args, **kwargs)
        self.poin_inspeksi = list(
            self.poin_inspeksi
            if self.poin_inspeksi is not None
            else ChecklistInspeksiC2C.objects.filter(aktif=True).order_by('urutan', 'pk')
        )
        for poin in self.poin_inspeksi:
            choices = [('lulus', 'Lulus'), ('gagal', 'Tidak lulus')]
            if not poin.wajib:
                choices.append(('tidak_berlaku', 'Tidak berlaku'))
            self.fields[f'poin_{poin.pk}'] = forms.ChoiceField(
                label=poin.nama,
                choices=choices,
                required=True,
                widget=forms.Select(attrs={'class': 'form-select'}),
            )
            self.fields[f'catatan_{poin.pk}'] = forms.CharField(
                label='Catatan',
                required=False,
                max_length=500,
                widget=forms.TextInput(attrs={'class': 'form-control'}),
            )

    def clean(self):
        data = super().clean()
        if not self.poin_inspeksi:
            raise ValidationError('Checklist inspeksi C2C belum dikonfigurasi.')
        poin_wajib = [poin for poin in self.poin_inspeksi if poin.wajib]
        if not poin_wajib:
            raise ValidationError('Minimal satu poin checklist inspeksi harus ditandai wajib.')
        lulus = all(
            data.get(f'poin_{poin.pk}') == 'lulus'
            for poin in poin_wajib
        )
        if lulus and not data.get('harga_rekomendasi'):
            self.add_error('harga_rekomendasi', 'Rekomendasi harga wajib diisi setelah inspeksi lulus.')
        return data

    @property
    def lulus(self):
        poin_wajib = [poin for poin in self.poin_inspeksi if poin.wajib]
        return bool(self.cleaned_data) and bool(poin_wajib) and all(
            self.cleaned_data.get(f'poin_{poin.pk}') == 'lulus'
            for poin in poin_wajib
        )


class LaporanPenjualanPemilikForm(forms.Form):
    nama_pembeli = forms.CharField(
        max_length=120, label='Nama pembeli',
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'name'}),
    )
    kontak_pembeli = forms.CharField(
        max_length=120, label='Kontak pembeli',
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'tel'}),
    )
    harga_final = forms.DecimalField(
        max_digits=12, decimal_places=0, min_value=1, label='Harga kesepakatan (Rp)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
    )
    tanggal_kesepakatan = forms.DateField(
        label='Tanggal kesepakatan',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    catatan_pelapor = forms.CharField(
        required=False, label='Catatan transaksi',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )

    def clean_nama_pembeli(self):
        return ' '.join(self.cleaned_data['nama_pembeli'].split())

    def clean_kontak_pembeli(self):
        kontak = ' '.join(self.cleaned_data['kontak_pembeli'].split())
        if not kontak:
            raise ValidationError('Kontak pembeli wajib diisi.')
        return kontak


class LaporanPenjualanMBGForm(LaporanPenjualanPemilikForm):
    pass


class VerifikasiPenjualanC2CForm(forms.Form):
    KEPUTUSAN_CHOICES = [
        ('verifikasi', 'Verifikasi transaksi'),
        ('tolak', 'Tolak laporan'),
    ]
    keputusan = forms.ChoiceField(
        choices=KEPUTUSAN_CHOICES, label='Keputusan',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    catatan = forms.CharField(
        required=False, label='Catatan verifikasi/penolakan',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )

    def clean(self):
        data = super().clean()
        if data.get('keputusan') == 'tolak' and not (data.get('catatan') or '').strip():
            self.add_error('catatan', 'Alasan penolakan wajib diisi.')
        return data


class SerahTerimaTitipJualForm(forms.Form):
    jenis = forms.ChoiceField(
        choices=SerahTerimaUnit.JENIS_SERAH_TERIMA, label='Jenis serah terima',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    tujuan_keluar = forms.ChoiceField(
        required=False,
        choices=[('', 'Pilih tujuan')] + SerahTerimaUnit.TUJUAN_KELUAR_CHOICES,
        label='Tujuan kendaraan keluar',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    tanggal_waktu = forms.DateTimeField(
        label='Tanggal & waktu',
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M'],
        widget=forms.DateTimeInput(
            attrs={'class': 'form-control', 'type': 'datetime-local'},
            format='%Y-%m-%dT%H:%M',
        ),
    )
    nama_penyerah = forms.CharField(
        max_length=100, label='Nama pihak penyerah',
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    nama_penerima = forms.CharField(
        max_length=100, label='Nama pihak penerima',
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    lokasi = forms.CharField(
        max_length=200, label='Lokasi penyimpanan/serah terima',
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    odometer_saat_ini = forms.IntegerField(
        min_value=0, label='Kilometer saat serah terima',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
    )
    jumlah_kunci = forms.IntegerField(
        min_value=0, label='Jumlah kunci',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
    )
    kondisi_unit = forms.ChoiceField(
        choices=SerahTerimaUnit.KONDISI_CHOICES, label='Kondisi kendaraan',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    kelengkapan_dokumen = forms.MultipleChoiceField(
        choices=SerahTerimaUnit.DOKUMEN_CHOICES,
        label='Kelengkapan dokumen/barang',
        widget=forms.CheckboxSelectMultiple,
    )
    catatan_kondisi = forms.CharField(
        required=False, label='Catatan kondisi',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )
    foto_kondisi = forms.ImageField(
        label='Foto kondisi kendaraan saat serah terima',
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp'}),
    )
    transaksi_id = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)

    def clean(self):
        data = super().clean()
        jenis = data.get('jenis')
        tujuan = data.get('tujuan_keluar')
        if jenis == 'masuk' and tujuan:
            self.add_error('tujuan_keluar', 'Tujuan hanya diisi untuk serah-terima keluar.')
        if jenis == 'keluar' and not tujuan:
            self.add_error('tujuan_keluar', 'Tujuan unit keluar wajib dipilih.')
        kelengkapan = data.get('kelengkapan_dokumen') or []
        if 'tidak_ada' in kelengkapan and len(kelengkapan) > 1:
            self.add_error('kelengkapan_dokumen', 'Pilih “Tidak ada” saja jika tidak menerima kelengkapan.')
        if data.get('foto_kondisi'):
            try:
                data['foto_kondisi'] = validasi_foto_titip_jual(data['foto_kondisi'])
            except ValidationError as error:
                self.add_error('foto_kondisi', error)
        return data


class SelesaikanPenjualanC2CForm(forms.Form):
    komisi_final = forms.DecimalField(
        max_digits=12, decimal_places=0, min_value=0,
        label='Komisi sesuai perjanjian (Rp)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': 0}),
    )
    komisi_diperiksa_berdasarkan = forms.CharField(
        label='Klausul perjanjian yang diperiksa',
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    catatan_administrasi = forms.CharField(
        label='Catatan penyelesaian administrasi',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )
    konfirmasi_perjanjian_diperiksa = forms.BooleanField(
        label='Saya telah memeriksa perjanjian titip-jual yang terverifikasi',
        required=True,
    )
    konfirmasi_administrasi_selesai = forms.BooleanField(
        label='Penyelesaian administrasi telah dilakukan',
        required=True,
    )

    def clean_komisi_diperiksa_berdasarkan(self):
        return ' '.join(self.cleaned_data['komisi_diperiksa_berdasarkan'].split())


class InquiryPembeliC2CForm(forms.Form):
    nama_pembeli = forms.CharField(
        max_length=120, label='Nama',
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'autocomplete': 'name',
        }),
    )
    whatsapp = forms.CharField(
        max_length=20, label='Nomor WhatsApp',
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'autocomplete': 'tel',
            'placeholder': '081234567890',
        }),
    )
    email = forms.EmailField(
        required=False, max_length=254, label='Email (opsional)',
        widget=forms.EmailInput(attrs={
            'class': 'form-control', 'autocomplete': 'email',
        }),
    )
    pesan = forms.CharField(
        required=False, max_length=1000, label='Pesan (opsional)',
        widget=forms.Textarea(attrs={
            'class': 'form-control', 'rows': 3,
            'placeholder': 'Tulis pertanyaan Anda tentang kendaraan ini.',
        }),
    )

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if user and user.is_authenticated:
            self.initial.setdefault('nama_pembeli', user.get_full_name() or user.username)
            self.initial.setdefault('whatsapp', user.no_whatsapp or '')
            self.initial.setdefault('email', user.email or '')

    def clean_nama_pembeli(self):
        nama = ' '.join(self.cleaned_data['nama_pembeli'].split())
        if not nama:
            raise ValidationError('Nama wajib diisi.')
        return nama

    def clean_whatsapp(self):
        whatsapp = normalisasi_whatsapp(self.cleaned_data.get('whatsapp'))
        validasi_whatsapp(whatsapp)
        return whatsapp

    def clean_pesan(self):
        return (self.cleaned_data.get('pesan') or '').strip()


class AdminInquiryC2CForm(forms.Form):
    status = forms.ChoiceField(
        choices=InquiryC2C.STATUS_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
    catatan_admin = forms.CharField(
        required=False, max_length=2000, label='Catatan internal',
        widget=forms.Textarea(attrs={
            'class': 'form-control form-control-sm', 'rows': 2,
            'placeholder': 'Catatan untuk tim admin (tidak ditampilkan ke pemilik).',
        }),
    )


class ProdukForm(forms.ModelForm):
    """
    Form tambah/ubah unit di katalog. Field mengikuti model `Produk` apa adanya,
    jadi data yang disimpan langsung menjadi isi katalog publik di database.
    """

    class Meta:
        model = Produk
        fields = [
            # Identitas unit
            'sku', 'nama', 'merek', 'kategori', 'tahun', 'warna', 'plat_nomor', 'lokasi',
            # Spesifikasi
            'transmisi', 'jarak_tempuh',
            # Harga
            'harga', 'harga_promo',
            # Status & sumber
            'tipe_penjual', 'status_stok',
            # Inspeksi
            'lulus_inspeksi', 'ringkasan_inspeksi',
            # Media & deskripsi
            'gambar_utama', 'deskripsi_singkat', 'deskripsi_detail',
        ]
        labels = {
            'sku': 'SKU (kode unit)',
            'nama': 'Nama Lengkap Unit',
            'merek': 'Merek',
            'kategori': 'Kategori',
            'tahun': 'Tahun',
            'warna': 'Warna',
            'plat_nomor': 'Plat Nomor',
            'lokasi': 'Lokasi Unit',
            'transmisi': 'Transmisi',
            'jarak_tempuh': 'Jarak Tempuh (km)',
            'harga': 'Harga OTR Normal (Rp)',
            'harga_promo': 'Harga Promo / Subsidi DP (Rp)',
            'tipe_penjual': 'Sumber Unit',
            'status_stok': 'Status Stok',
            'lulus_inspeksi': 'Lulus inspeksi kendaraan',
            'ringkasan_inspeksi': 'Ringkasan hasil inspeksi (opsional)',
            'gambar_utama': 'Foto Utama',
            'deskripsi_singkat': 'Deskripsi Singkat (untuk kartu katalog)',
            'deskripsi_detail': 'Deskripsi Detail & Spesifikasi',
        }
        help_texts = {
            'harga_promo': 'Opsional. Kosongkan jika tidak ada promo. Harga promo harus lebih rendah dari harga normal.',
            'gambar_utama': 'JPG, PNG, atau WEBP. Maksimal 5 MB. Disarankan rasio 4:3 (landscape).',
            'deskripsi_singkat': '2–3 kalimat yang tampil di kartu katalog.',
        }
        widgets = {
            'sku': forms.TextInput(attrs={'placeholder': 'MBG-SUV-HYD-001', 'autocomplete': 'off'}),
            'nama': forms.TextInput(attrs={'placeholder': 'Hyundai Palisade 2.2 Signature AT 2021'}),
            'merek': forms.TextInput(attrs={'placeholder': 'Toyota', 'list': 'daftar-merek', 'autocomplete': 'off'}),
            'kategori': forms.TextInput(attrs={'placeholder': 'SUV, MPV, City Car', 'list': 'daftar-kategori', 'autocomplete': 'off'}),
            'tahun': forms.NumberInput(attrs={'placeholder': '2021', 'inputmode': 'numeric'}),
            'warna': forms.TextInput(attrs={'placeholder': 'Putih'}),
            'plat_nomor': forms.TextInput(attrs={'placeholder': 'DD 1234 XX'}),
            'lokasi': forms.TextInput(attrs={'placeholder': 'Makassar'}),
            'jarak_tempuh': forms.NumberInput(attrs={'placeholder': '35000', 'min': 0, 'inputmode': 'numeric'}),
            'harga': forms.NumberInput(attrs={'placeholder': '250000000', 'min': 0, 'step': 1000, 'data-rupiah': '1', 'inputmode': 'numeric'}),
            'harga_promo': forms.NumberInput(attrs={'placeholder': '(opsional)', 'min': 0, 'step': 1000, 'data-rupiah': '1', 'inputmode': 'numeric'}),
            'ringkasan_inspeksi': forms.Textarea(attrs={'rows': 2}),
            'gambar_utama': forms.FileInput(attrs={'accept': 'image/jpeg,image/png,image/webp'}),
            'deskripsi_singkat': forms.Textarea(attrs={'rows': 3}),
            'deskripsi_detail': forms.Textarea(attrs={'rows': 8}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Catat foto utama lama agar bisa dihapus dari storage saat diganti.
        self._foto_lama = (
            self.instance.gambar_utama.name
            if self.instance.pk and self.instance.gambar_utama else None
        )
        if (
            self.instance.pk
            and self.instance.ringkasan_inspeksi == RINGKASAN_INSPEKSI_DEFAULT_LEGACY
        ):
            self.initial['ringkasan_inspeksi'] = ''

        # Pilihan "Pilih…" yang jelas untuk dropdown, tanpa mengubah pilihan model.
        for nama in ('transmisi', 'tipe_penjual', 'status_stok'):
            self.fields[nama].widget.attrs['class'] = 'form-select'

        # Saran merek/kategori dari data yang sudah ada → penulisan konsisten
        # (mis. tidak muncul "Toyota" dan "toyota" sebagai dua merek berbeda).
        self.saran_merek = list(Produk.objects.order_by('merek').values_list('merek', flat=True).distinct())
        self.saran_kategori = list(Produk.objects.order_by('kategori').values_list('kategori', flat=True).distinct())

        # Kelas Bootstrap untuk field lainnya.
        for nama, field in self.fields.items():
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs['class'] = 'form-check-input'
            elif not w.attrs.get('class'):
                w.attrs['class'] = 'form-control'

    # ── Validasi per field ─────────────────────────────
    def clean_sku(self):
        sku = (self.cleaned_data.get('sku') or '').strip().upper()
        if not re.match(r'^[A-Z0-9][A-Z0-9._-]*$', sku):
            raise ValidationError("SKU hanya boleh huruf, angka, titik, strip (-), dan underscore (_).")
        if Produk.objects.filter(sku__iexact=sku).exclude(pk=self.instance.pk).exists():
            raise ValidationError("SKU ini sudah dipakai unit lain. Gunakan kode yang berbeda.")
        return sku

    def clean_nama(self):
        return ' '.join((self.cleaned_data.get('nama') or '').split())

    def clean_merek(self):
        merek = ' '.join((self.cleaned_data.get('merek') or '').split())
        # Samakan penulisan dengan merek yang sudah ada (tidak peka huruf besar/kecil).
        for ada in self.saran_merek:
            if ada.lower() == merek.lower():
                return ada
        return merek

    def clean_kategori(self):
        kategori = ' '.join((self.cleaned_data.get('kategori') or '').split())
        for ada in self.saran_kategori:
            if ada.lower() == kategori.lower():
                return ada
        return kategori

    def clean_tahun(self):
        tahun = self.cleaned_data.get('tahun')
        batas = timezone.localdate().year + 1
        if tahun is not None and not (1980 <= tahun <= batas):
            raise ValidationError(f"Tahun harus antara 1980 dan {batas}.")
        return tahun

    def clean_jarak_tempuh(self):
        km = self.cleaned_data.get('jarak_tempuh')
        if km is not None and not (0 <= km <= 2_000_000):
            raise ValidationError("Jarak tempuh harus antara 0 dan 2.000.000 km.")
        return km

    def clean_harga(self):
        harga = self.cleaned_data.get('harga')
        if harga is not None and harga <= 0:
            raise ValidationError("Harga harus lebih besar dari 0.")
        return harga

    def clean_plat_nomor(self):
        return ' '.join((self.cleaned_data.get('plat_nomor') or '').upper().split())

    def clean_gambar_utama(self):
        return validasi_foto_mobil(self.cleaned_data.get('gambar_utama'))

    def clean(self):
        data = super().clean()
        harga, promo = data.get('harga'), data.get('harga_promo')
        if harga is not None and promo is not None and promo >= harga:
            self.add_error('harga_promo', "Harga promo harus lebih rendah dari harga normal.")
        return data

    def save(self, commit=True):
        produk = super().save(commit=commit)
        if commit:
            # Hapus file foto lama dari storage jika sudah diganti.
            nama_sekarang = produk.gambar_utama.name if produk.gambar_utama else None
            if self._foto_lama and self._foto_lama != nama_sekarang:
                produk.gambar_utama.storage.delete(self._foto_lama)
        return produk


# ═══════════════════════════════════════════════════════════════════
# FORM KATEGORI ARTIKEL
# ═══════════════════════════════════════════════════════════════════

def validasi_gambar_artikel(f):
    """Validasi tipe dan ukuran gambar untuk artikel (maks 5 MB)."""
    if f is None:
        return f
    if not isinstance(f, UploadedFile):
        return f
    tipe_diizinkan = ['image/jpeg', 'image/png', 'image/webp']
    if hasattr(f, 'content_type') and f.content_type not in tipe_diizinkan:
        raise ValidationError("Format gambar tidak didukung. Gunakan JPEG, PNG, atau WebP.")
    ext = (f.name or '').rsplit('.', 1)[-1].lower()
    if ext not in ('jpg', 'jpeg', 'png', 'webp'):
        raise ValidationError("Ekstensi file tidak valid. Gunakan .jpg, .jpeg, .png, atau .webp.")
    if f.size > 5 * 1024 * 1024:
        raise ValidationError("Ukuran gambar tidak boleh melebihi 5 MB.")
    return f


class KategoriArtikelForm(forms.ModelForm):
    class Meta:
        model  = KategoriArtikel
        fields = ['nama', 'slug', 'deskripsi']
        widgets = {
            'nama': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Nama kategori, mis. Tips Membeli Mobil',
                'maxlength': 100,
            }),
            'slug': forms.TextInput(attrs={
                'class': 'form-control font-monospace',
                'placeholder': 'otomatis-dari-nama (kosongkan untuk auto)',
            }),
            'deskripsi': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Deskripsi singkat kategori (opsional)',
            }),
        }

    def clean_nama(self):
        nama = (self.cleaned_data.get('nama') or '').strip()
        if not nama:
            raise ValidationError("Nama kategori tidak boleh kosong.")
        return nama

    def clean_slug(self):
        slug = (self.cleaned_data.get('slug') or '').strip()
        if slug:
            from django.utils.text import slugify
            slug = slugify(slug)
        return slug


# ═══════════════════════════════════════════════════════════════════
# FORM ARTIKEL & BERITA
# ═══════════════════════════════════════════════════════════════════

class ArtikelForm(forms.ModelForm):
    class Meta:
        model  = Artikel
        fields = [
            'judul', 'slug', 'ringkasan', 'isi',
            'gambar_utama', 'kategori', 'status',
            'meta_title', 'meta_description',
        ]
        widgets = {
            'judul': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Judul artikel',
                'maxlength': 200,
            }),
            'slug': forms.TextInput(attrs={
                'class': 'form-control font-monospace',
                'placeholder': 'otomatis-dari-judul (kosongkan untuk auto)',
            }),
            'ringkasan': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Ringkasan singkat yang tampil di daftar artikel',
            }),
            'isi': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 15,
                'placeholder': 'Isi artikel lengkap...',
                'id': 'id_isi',
            }),
            'kategori': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'meta_title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Meta title untuk SEO (opsional)',
                'maxlength': 200,
            }),
            'meta_description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Meta description untuk SEO (opsional)',
            }),
            'gambar_utama': forms.ClearableFileInput(attrs={
                'class': 'form-control',
                'accept': 'image/jpeg,image/png,image/webp',
            }),
        }

    def clean_judul(self):
        judul = (self.cleaned_data.get('judul') or '').strip()
        if not judul:
            raise ValidationError("Judul artikel tidak boleh kosong.")
        return judul

    def clean_ringkasan(self):
        v = (self.cleaned_data.get('ringkasan') or '').strip()
        if not v:
            raise ValidationError("Ringkasan tidak boleh kosong.")
        return v

    def clean_isi(self):
        v = (self.cleaned_data.get('isi') or '').strip()
        if not v:
            raise ValidationError("Isi artikel tidak boleh kosong.")
        return v

    def clean_slug(self):
        slug = (self.cleaned_data.get('slug') or '').strip()
        if slug:
            from django.utils.text import slugify
            slug = slugify(slug)
        return slug

    def clean_gambar_utama(self):
        return validasi_gambar_artikel(self.cleaned_data.get('gambar_utama'))


# ═══════════════════════════════════════════════════════════════════
# FORM HALAMAN WEBSITE
# ═══════════════════════════════════════════════════════════════════

class HalamanWebsiteForm(forms.ModelForm):
    # Sengaja CharField, bukan SlugField bawaan model: SlugField menolak input seperti
    # "Kebijakan Privasi!!" sebelum clean_slug() sempat merapikannya.
    slug = forms.CharField(
        required=False, max_length=220, label='Slug',
        widget=forms.TextInput(attrs={
            'class': 'form-control font-monospace',
            'placeholder': 'otomatis-dari-judul (kosongkan untuk auto)',
        }),
    )

    class Meta:
        model  = HalamanWebsite
        fields = [
            'judul', 'slug', 'ringkasan', 'isi',
            'status', 'tampil_di_footer', 'urutan',
            'meta_title', 'meta_description',
        ]
        labels = {
            'urutan': 'Urutan tampil',
        }
        widgets = {
            'judul': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: Tentang Kami, Syarat & Ketentuan',
                'maxlength': 200,
            }),
            'slug': forms.TextInput(attrs={
                'class': 'form-control font-monospace',
                'placeholder': 'otomatis-dari-judul (kosongkan untuk auto)',
            }),
            'ringkasan': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Satu atau dua kalimat pengantar (opsional)',
            }),
            'isi': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 16,
                'placeholder': 'Isi halaman lengkap...',
            }),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'tampil_di_footer': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
                'role': 'switch',
            }),
            'urutan': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': 0,
                'inputmode': 'numeric',
            }),
            'meta_title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Meta title untuk SEO (opsional)',
                'maxlength': 200,
            }),
            'meta_description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Meta description untuk SEO (opsional)',
            }),
        }

    def clean_judul(self):
        judul = ' '.join((self.cleaned_data.get('judul') or '').split())
        if not judul:
            raise ValidationError("Judul halaman tidak boleh kosong.")
        return judul

    def clean_ringkasan(self):
        return (self.cleaned_data.get('ringkasan') or '').strip()

    def clean_isi(self):
        isi = (self.cleaned_data.get('isi') or '').strip()
        if not isi:
            raise ValidationError("Isi halaman tidak boleh kosong.")
        return isi

    def clean_slug(self):
        slug = (self.cleaned_data.get('slug') or '').strip()
        if slug:
            from django.utils.text import slugify
            slug = slugify(slug)
        return slug


# ═══════════════════════════════════════════════════════════════════
# FORM HERO SLIDE
# ═══════════════════════════════════════════════════════════════════

class HeroSlideForm(forms.ModelForm):
    """
    Form tambah/ubah slide hero beranda. Gambar divalidasi dengan aturan yang sama
    seperti foto mobil (maks 5 MB, format asli JPG/PNG/WEBP, nama file diacak).
    """
    hapus_gambar = forms.BooleanField(
        required=False,
        label='Hapus gambar latar saat ini',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model  = HeroSlide
        fields = [
            'judul', 'judul_sorot', 'deskripsi', 'label_promo',
            'gambar', 'teks_tombol', 'link_tombol', 'status', 'urutan',
        ]
        labels = {
            'urutan': 'Urutan tampil',
        }
        widgets = {
            'judul': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: Mobil Bekas Berkualitas',
                'maxlength': 200,
            }),
            'judul_sorot': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: Transparan & Terpercaya di Makassar',
                'maxlength': 200,
            }),
            'deskripsi': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Kalimat pendukung di bawah judul (opsional)',
            }),
            'label_promo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: PROMO MAKASSAR — Subsidi DP s/d Rp 15 Juta',
                'maxlength': 150,
            }),
            'gambar': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/jpeg,image/png,image/webp',
            }),
            'teks_tombol': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: Jelajahi Unit Tersedia',
                'maxlength': 60,
            }),
            'link_tombol': forms.TextInput(attrs={
                'class': 'form-control font-monospace',
                'placeholder': '/katalog/  atau  #titip-jual  atau  https://...',
                'maxlength': 300,
                'autocomplete': 'off',
            }),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'urutan': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': 0,
                'inputmode': 'numeric',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Catat gambar lama agar bisa dihapus dari storage saat diganti/dihapus.
        self._gambar_lama = (
            self.instance.gambar.name
            if self.instance.pk and self.instance.gambar else None
        )

    def clean_judul(self):
        judul = ' '.join((self.cleaned_data.get('judul') or '').split())
        if not judul:
            raise ValidationError("Judul slide tidak boleh kosong.")
        return judul

    def clean_judul_sorot(self):
        return ' '.join((self.cleaned_data.get('judul_sorot') or '').split())

    def clean_label_promo(self):
        return ' '.join((self.cleaned_data.get('label_promo') or '').split())

    def clean_deskripsi(self):
        return (self.cleaned_data.get('deskripsi') or '').strip()

    def clean_teks_tombol(self):
        return ' '.join((self.cleaned_data.get('teks_tombol') or '').split())

    def clean_link_tombol(self):
        return (self.cleaned_data.get('link_tombol') or '').strip()

    def clean_gambar(self):
        return validasi_foto_mobil(self.cleaned_data.get('gambar'))

    def clean(self):
        data = super().clean()
        teks, link = data.get('teks_tombol'), data.get('link_tombol')
        # Tombol hanya tampil jika teks DAN link sama-sama terisi.
        if teks and not link and 'link_tombol' not in self.errors:
            self.add_error('link_tombol', "Isi link tombol, atau kosongkan teks tombol.")
        if link and not teks and 'teks_tombol' not in self.errors:
            self.add_error('teks_tombol', "Isi teks tombol, atau kosongkan link tombol.")
        return data

    def save(self, commit=True):
        slide = super().save(commit=False)
        ada_gambar_baru = isinstance(self.cleaned_data.get('gambar'), UploadedFile)
        if self.cleaned_data.get('hapus_gambar') and not ada_gambar_baru:
            slide.gambar = None
        if commit:
            slide.save()
            # Hapus file lama dari storage jika sudah diganti atau dihapus.
            nama_sekarang = slide.gambar.name if slide.gambar else None
            if self._gambar_lama and self._gambar_lama != nama_sekarang:
                slide.gambar.storage.delete(self._gambar_lama)
        return slide



# ═══════════════════════════════════════════════════════════════════
# FORM KERJA SAMA / MITRA
# ═══════════════════════════════════════════════════════════════════

class MitraForm(forms.ModelForm):
    """
    Form tambah/ubah mitra. Logo divalidasi dengan aturan yang sama seperti foto mobil
    (maks 5 MB, format asli JPG/PNG/WEBP, nama file diacak).
    """
    hapus_logo = forms.BooleanField(
        required=False,
        label='Hapus logo saat ini',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model  = Mitra
        fields = ['nama', 'jenis', 'keterangan', 'logo', 'situs', 'status', 'urutan']
        labels = {
            'urutan': 'Urutan tampil',
        }
        widgets = {
            'nama': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: Bank Mandiri Syariah',
                'maxlength': 150,
            }),
            'jenis': forms.Select(attrs={'class': 'form-select'}),
            'keterangan': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Contoh: Mitra pembiayaan kredit mobil',
                'maxlength': 160,
            }),
            'logo': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/jpeg,image/png,image/webp',
            }),
            'situs': forms.TextInput(attrs={
                'class': 'form-control font-monospace',
                'placeholder': 'https://www.contoh.co.id',
                'maxlength': 300,
                'autocomplete': 'off',
            }),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'urutan': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': 0,
                'inputmode': 'numeric',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Catat logo lama agar bisa dihapus dari storage saat diganti/dihapus.
        self._logo_lama = (
            self.instance.logo.name
            if self.instance.pk and self.instance.logo else None
        )

    def clean_nama(self):
        nama = ' '.join((self.cleaned_data.get('nama') or '').split())
        if not nama:
            raise ValidationError("Nama mitra tidak boleh kosong.")
        return nama

    def clean_keterangan(self):
        return ' '.join((self.cleaned_data.get('keterangan') or '').split())

    def clean_situs(self):
        return (self.cleaned_data.get('situs') or '').strip()

    def clean_logo(self):
        return validasi_foto_mobil(self.cleaned_data.get('logo'))

    def save(self, commit=True):
        mitra = super().save(commit=False)
        ada_logo_baru = isinstance(self.cleaned_data.get('logo'), UploadedFile)
        if self.cleaned_data.get('hapus_logo') and not ada_logo_baru:
            mitra.logo = None
        if commit:
            mitra.save()
            # Hapus file lama dari storage jika sudah diganti atau dihapus.
            nama_sekarang = mitra.logo.name if mitra.logo else None
            if self._logo_lama and self._logo_lama != nama_sekarang:
                mitra.logo.storage.delete(self._logo_lama)
        return mitra



# ═══════════════════════════════════════════════════════════════════
# FORM PENGATURAN WEBSITE
# ═══════════════════════════════════════════════════════════════════

class RekeningPembayaranForm(forms.ModelForm):
    class Meta:
        model = RekeningPembayaran
        fields = ['nama_bank', 'nomor_rekening', 'nama_pemilik', 'logo', 'aktif', 'utama']
        widgets = {
            'nama_bank': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contoh: BCA'}),
            'nomor_rekening': forms.TextInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'Nomor rekening resmi MBG'}),
            'nama_pemilik': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Nama pemilik rekening resmi'}),
            'logo': forms.ClearableFileInput(attrs={'class': 'form-control'}),
            'aktif': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'utama': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class PengaturanWebsiteForm(forms.ModelForm):
    # whatsapp dideklarasikan CharField (tanpa validator model) agar input longgar seperti
    # "0812-3456-7890" dinormalkan lebih dulu oleh clean_whatsapp(), baru divalidasi.
    whatsapp = forms.CharField(
        max_length=30, label='Nomor WhatsApp',
        widget=forms.TextInput(attrs={
            'class': 'form-control font-monospace',
            'placeholder': '0812-3456-7890',
            'inputmode': 'tel',
            'autocomplete': 'off',
        }),
    )

    hapus_logo = forms.BooleanField(
        required=False, label='Hapus logo saat ini',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    hapus_favicon = forms.BooleanField(
        required=False, label='Hapus favicon saat ini',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model  = PengaturanWebsite
        fields = [
            'whatsapp', 'email', 'alamat', 'alamat_singkat', 'jam_buka', 'link_peta',
            'deskripsi_footer', 'instagram', 'facebook', 'tiktok', 'youtube',
            'logo', 'favicon',
        ]
        widgets = {
            'logo': forms.FileInput(attrs={
                'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp',
            }),
            'favicon': forms.FileInput(attrs={
                'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp',
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control', 'placeholder': 'halo@contoh.com',
            }),
            'alamat': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 2, 'maxlength': 250,
                'placeholder': 'Alamat lengkap showroom/garasi',
            }),
            'alamat_singkat': forms.TextInput(attrs={
                'class': 'form-control', 'maxlength': 120,
                'placeholder': 'Contoh: Bonto Maeo, Mannuruki, Makassar',
            }),
            'jam_buka': forms.TextInput(attrs={
                'class': 'form-control', 'maxlength': 120,
                'placeholder': 'Contoh: 08.30 – 18.00 WITA Setiap Hari',
            }),
            'link_peta': forms.URLInput(attrs={
                'class': 'form-control font-monospace',
                'placeholder': 'https://maps.app.goo.gl/...',
                'autocomplete': 'off',
            }),
            'deskripsi_footer': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 3,
                'placeholder': 'Kalimat singkat tentang MBG di footer (kosongkan untuk menyembunyikan)',
            }),
            'instagram': forms.URLInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'https://instagram.com/akun', 'autocomplete': 'off'}),
            'facebook':  forms.URLInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'https://facebook.com/halaman', 'autocomplete': 'off'}),
            'tiktok':    forms.URLInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'https://tiktok.com/@akun', 'autocomplete': 'off'}),
            'youtube':   forms.URLInput(attrs={'class': 'form-control font-monospace', 'placeholder': 'https://youtube.com/@kanal', 'autocomplete': 'off'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Catat nama berkas lama agar bisa dihapus dari storage saat diganti/dihapus.
        self._berkas_lama = {
            kolom: (getattr(self.instance, kolom).name
                    if self.instance.pk and getattr(self.instance, kolom) else None)
            for kolom in ('logo', 'favicon')
        }

    def clean_logo(self):
        return validasi_foto_mobil(self.cleaned_data.get('logo'))

    def clean_favicon(self):
        favicon = self.cleaned_data.get('favicon')
        if isinstance(favicon, UploadedFile) and favicon.size > FAVICON_MAKS_BYTE:
            raise ValidationError("Ukuran favicon terlalu besar. Maksimal 1 MB.")
        return validasi_foto_mobil(favicon)

    def save(self, commit=True):
        obj = super().save(commit=False)
        for kolom in ('logo', 'favicon'):
            ada_baru = isinstance(self.cleaned_data.get(kolom), UploadedFile)
            if self.cleaned_data.get(f'hapus_{kolom}') and not ada_baru:
                setattr(obj, kolom, None)
        if commit:
            obj.save()
            for kolom, lama in self._berkas_lama.items():
                berkas = getattr(obj, kolom)
                if lama and lama != (berkas.name if berkas else None):
                    berkas.storage.delete(lama)
        return obj

    def clean_whatsapp(self):
        nomor = normalisasi_whatsapp(self.cleaned_data.get('whatsapp'))
        validasi_whatsapp(nomor)   # melempar ValidationError jika bukan nomor Indonesia
        return nomor

    def clean_alamat(self):
        alamat = ' '.join((self.cleaned_data.get('alamat') or '').split())
        if not alamat:
            raise ValidationError("Alamat lengkap tidak boleh kosong.")
        return alamat

    def clean_alamat_singkat(self):
        alamat = ' '.join((self.cleaned_data.get('alamat_singkat') or '').split())
        if not alamat:
            raise ValidationError("Alamat singkat tidak boleh kosong.")
        return alamat

    def clean_jam_buka(self):
        jam = ' '.join((self.cleaned_data.get('jam_buka') or '').split())
        if not jam:
            raise ValidationError("Jam operasional tidak boleh kosong.")
        return jam

    def clean_deskripsi_footer(self):
        return ' '.join((self.cleaned_data.get('deskripsi_footer') or '').split())

    def _bersihkan_url(self, nama):
        return (self.cleaned_data.get(nama) or '').strip()

    def clean_link_peta(self):
        return self._bersihkan_url('link_peta')

    def clean_instagram(self):
        return self._bersihkan_url('instagram')

    def clean_facebook(self):
        return self._bersihkan_url('facebook')

    def clean_tiktok(self):
        return self._bersihkan_url('tiktok')

    def clean_youtube(self):
        return self._bersihkan_url('youtube')


# ═══════════════════════════════════════════════════════════════════
# FORM CHECKOUT PEMBELIAN MOBIL (CUSTOMER PURCHASE FLOW)
# ═══════════════════════════════════════════════════════════════════

class CheckoutPembelianForm(forms.Form):
    """
    Formulir checkout pembelian mobil oleh pelanggan terautentikasi (Sprint 2).
    Mengumpulkan identitas pemesan, rencana pembayaran booking, dan penyerahan unit.
    """
    nama_pelanggan = forms.CharField(
        max_length=120,
        label="Nama Lengkap Pemesan",
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Nama lengkap sesuai KTP',
            'autocomplete': 'name',
            'required': True,
        }),
    )
    no_whatsapp = forms.CharField(
        max_length=20,
        label="Nomor WhatsApp Aktif",
        help_text="Format nomor Indonesia, misal: 0812-3456-7890 atau 6281234567890",
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': '0812-3456-7890',
            'autocomplete': 'tel',
            'required': True,
        }),
    )
    email = forms.EmailField(
        required=False,
        label="Alamat Email (Opsional)",
        help_text="Digunakan untuk pengiriman salinan pesanan dan bukti transaksi",
        widget=forms.EmailInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'nama@email.com',
            'autocomplete': 'email',
        }),
    )
    saluran_pembayaran = forms.ChoiceField(
        choices=PesananPembelian.SALURAN_PEMBAYARAN_CHOICES,
        label="Kanal Pembayaran",
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
        initial='midtrans',
    )
    metode_pembayaran = forms.ChoiceField(
        choices=PesananPembelian.METODE_PEMBAYARAN_CHOICES,
        label="Rencana Pembelian",
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
        initial='cash',
    )
    opsi_penyerahan = forms.ChoiceField(
        choices=PesananPembelian.OPSI_PENYERAHAN_CHOICES,
        label="Pilihan Penyerahan Kendaraan",
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
        initial='showroom',
    )
    alamat_pengantaran = forms.CharField(
        required=False,
        label="Alamat Pengantaran Unit",
        help_text="Wajib diisi jika memilih opsi pengantaran via truk towing ke rumah.",
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Alamat lengkap tujuan pengantaran towing (nama jalan, nomor rumah, RT/RW, kelurahan, kecamatan, patokan lokasi)...',
        }),
    )

    def __init__(self, *args, jenis_pembelian='booking', **kwargs):
        self.jenis_pembelian = jenis_pembelian
        super().__init__(*args, **kwargs)

    def clean_nama_pelanggan(self):
        nama = ' '.join((self.cleaned_data.get('nama_pelanggan') or '').split())
        if not nama:
            raise ValidationError("Nama pelanggan wajib diisi.")
        return nama

    def clean_no_whatsapp(self):
        nomor_mentah = self.cleaned_data.get('no_whatsapp') or ''
        nomor = normalisasi_whatsapp(nomor_mentah)
        validasi_whatsapp(nomor)
        return nomor

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data['jenis_pembelian'] = self.jenis_pembelian
        if (
            self.jenis_pembelian == 'beli_langsung'
            and cleaned_data.get('metode_pembayaran') == 'kredit'
        ):
            cleaned_data['saluran_pembayaran'] = 'transfer'
        opsi = cleaned_data.get('opsi_penyerahan')
        alamat = (cleaned_data.get('alamat_pengantaran') or '').strip()
        if opsi == 'towing' and not alamat:
            self.add_error('alamat_pengantaran', "Alamat pengantaran wajib diisi jika memilih pengantaran towing.")
        return cleaned_data


class PengajuanKreditForm(forms.Form):
    """
    Formulir khusus pengajuan kredit simulasi MBG (terpisah dari checkout Cash).
    """
    nama_pelanggan = forms.CharField(
        max_length=120,
        label="Nama Lengkap Pemohon",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Nama lengkap sesuai KTP',
            'autocomplete': 'name',
            'required': True,
        }),
    )
    no_whatsapp = forms.CharField(
        max_length=20,
        label="Nomor WhatsApp Aktif",
        help_text="Format nomor Indonesia, misal: 0812-3456-7890 atau 6281234567890",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': '0812-3456-7890',
            'autocomplete': 'tel',
            'required': True,
        }),
    )
    email = forms.EmailField(
        required=False,
        label="Alamat Email (Opsional)",
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'nama@email.com',
            'autocomplete': 'email',
        }),
    )
    alamat_domisili = forms.CharField(
        max_length=300,
        label="Alamat Domisili Saat Ini",
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Alamat lengkap tempat tinggal saat ini (jalan, kelurahan, kecamatan, kota)',
            'required': True,
        }),
    )
    pekerjaan = forms.CharField(
        max_length=80,
        label="Pekerjaan",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Contoh: Karyawan Swasta, Wiraswasta, ASN',
            'required': True,
        }),
    )
    nama_perusahaan = forms.CharField(
        max_length=120,
        label="Nama Perusahaan / Usaha",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Nama tempat bekerja atau nama usaha',
            'required': True,
        }),
    )
    lama_bekerja = forms.CharField(
        max_length=60,
        label="Lama Bekerja / Usaha",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Contoh: 3 tahun',
            'required': True,
        }),
    )
    penghasilan_bulanan = forms.IntegerField(
        min_value=1,
        label="Penghasilan Bulanan (Rp)",
        help_text="Masukkan angka nominal penghasilan per bulan tanpa titik/koma.",
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'placeholder': 'Contoh: 12000000',
            'min': '1',
            'step': '100000',
            'required': True,
        }),
    )
    opsi_penyerahan = forms.ChoiceField(
        choices=PesananPembelian.OPSI_PENYERAHAN_CHOICES,
        label="Pilihan Penyerahan Unit",
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
        initial='showroom',
    )
    alamat_pengantaran = forms.CharField(
        required=False,
        label="Alamat Pengantaran Towing",
        help_text="Wajib diisi jika memilih pengantaran via truk towing setelah DP diverifikasi.",
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Alamat tujuan pengantaran unit (jika memilih towing)',
        }),
    )
    catatan_tambahan = forms.CharField(
        required=False,
        max_length=300,
        label="Catatan Tambahan (Opsional)",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Informasi tambahan untuk Mitra Pembiayaan (opsional)',
        }),
    )

    def clean_nama_pelanggan(self):
        nama = ' '.join((self.cleaned_data.get('nama_pelanggan') or '').split())
        if not nama:
            raise ValidationError("Nama lengkap pemohon wajib diisi.")
        return nama

    def clean_no_whatsapp(self):
        nomor_mentah = self.cleaned_data.get('no_whatsapp') or ''
        nomor = normalisasi_whatsapp(nomor_mentah)
        validasi_whatsapp(nomor)
        return nomor

    def _clean_teks_wajib(self, field, label):
        nilai = ' '.join((self.cleaned_data.get(field) or '').split())
        if not nilai:
            raise ValidationError(f"{label} wajib diisi.")
        return nilai

    def clean_alamat_domisili(self):
        return self._clean_teks_wajib('alamat_domisili', 'Alamat domisili')

    def clean_pekerjaan(self):
        return self._clean_teks_wajib('pekerjaan', 'Pekerjaan')

    def clean_nama_perusahaan(self):
        return self._clean_teks_wajib('nama_perusahaan', 'Nama perusahaan atau usaha')

    def clean_lama_bekerja(self):
        return self._clean_teks_wajib('lama_bekerja', 'Lama bekerja atau usaha')

    def clean(self):
        cleaned_data = super().clean()
        opsi = cleaned_data.get('opsi_penyerahan')
        alamat = (cleaned_data.get('alamat_pengantaran') or '').strip()
        if opsi == 'towing' and not alamat:
            self.add_error('alamat_pengantaran', "Alamat pengantaran wajib diisi jika memilih pengantaran towing.")
        return cleaned_data


class KonfirmasiPengajuanKreditForm(forms.Form):
    """Persetujuan kebenaran data sebelum mengirim pengajuan kredit."""
    persetujuan_data = forms.BooleanField(
        required=True,
        label="Saya menyatakan seluruh data pengajuan kredit yang dimasukkan adalah benar dan bersedia mengikuti proses review Mitra Pembiayaan (Simulasi).",
        error_messages={'required': 'Anda wajib menyetujui pernyataan kebenaran data sebelum mengirim pengajuan kredit.'},
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )


class KanalPembayaranPembelianForm(forms.Form):
    saluran_pembayaran = forms.ChoiceField(
        choices=PesananPembelian.SALURAN_PEMBAYARAN_CHOICES,
        label='Kanal Pembayaran',
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'}),
    )


class KonfirmasiTransferPesananForm(forms.Form):
    nomor_referensi = forms.CharField(
        max_length=100,
        min_length=3,
        label='Nomor referensi transfer',
        help_text='Masukkan nomor referensi yang tercantum pada bukti transfer.',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'maxlength': '100',
            'autocomplete': 'off',
            'required': True,
        }),
    )
    bukti_transfer = forms.FileField(
        label='Bukti transfer',
        help_text='Unggah bukti transfer berupa PDF, JPG, PNG, atau WEBP (maksimal 10 MB).',
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': '.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp',
            'required': True,
        }),
    )

    def clean_nomor_referensi(self):
        referensi = ' '.join((self.cleaned_data.get('nomor_referensi') or '').split())
        if not referensi:
            raise ValidationError('Nomor referensi transfer wajib diisi.')
        return referensi

    def clean_bukti_transfer(self):
        return validasi_dokumen_titip_jual(self.cleaned_data['bukti_transfer'])


class PembayaranManualPesananForm(forms.Form):
    jenis = forms.ChoiceField(
        choices=(),
        label='Jenis pembayaran',
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
    nominal = forms.DecimalField(
        max_digits=12,
        min_value=Decimal('1'),
        decimal_places=0,
        label='Nominal (Rp)',
        widget=forms.NumberInput(attrs={
            'class': 'form-control form-control-sm',
            'min': '1',
            'step': '1',
        }),
    )
    saluran = forms.ChoiceField(
        choices=[
            ('transfer', 'Transfer Bank Manual'),
            ('tunai', 'Tunai di Showroom'),
        ],
        label='Kanal manual',
        widget=forms.Select(attrs={'class': 'form-select form-select-sm'}),
    )
    nomor_referensi = forms.CharField(
        required=False,
        max_length=100,
        label='Nomor referensi',
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-sm',
            'maxlength': '100',
        }),
    )
    catatan = forms.CharField(
        required=False,
        label='Catatan',
        widget=forms.TextInput(attrs={'class': 'form-control form-control-sm'}),
    )

    def __init__(self, *args, pesanan, **kwargs):
        super().__init__(*args, **kwargs)
        self.pesanan = pesanan
        choices = []
        if pesanan.status == 'menunggu_booking_fee' and pesanan.jenis_pembelian == 'booking':
            choices.append(('booking_fee', 'Booking Fee'))
        if (
            pesanan.status == 'menunggu_dp_kredit'
            and pesanan.jenis_pembelian == 'beli_langsung'
            and pesanan.metode_pembayaran == 'kredit'
            and not pesanan.pembayaran.filter(
                jenis='dp',
                status__in=('menunggu_verifikasi', 'terverifikasi'),
            ).exists()
        ):
            choices.append(('dp', 'Uang Muka Kredit (DP 20%)'))
        if pesanan.booking_masih_berlaku() and pesanan.sisa_pembayaran() > 0:
            choices.extend([
                ('dp', 'Uang Muka (DP)'),
                ('pelunasan', 'Pelunasan'),
            ])
        if (
            pesanan.status == 'kredit_aktif'
            and pesanan.jenis_pembelian == 'beli_langsung'
            and pesanan.metode_pembayaran == 'kredit'
            and pesanan.sisa_pembayaran() > 0
            and not pesanan.pembayaran.filter(
                jenis='angsuran',
                status='menunggu_verifikasi',
            ).exists()
        ):
            choices.append(('angsuran', 'Angsuran Kredit'))
        self.fields['jenis'].choices = choices
        self.saldo = pesanan.sisa_pembayaran()

    def clean(self):
        cleaned_data = super().clean()
        jenis = cleaned_data.get('jenis')
        nominal = cleaned_data.get('nominal')
        saluran = cleaned_data.get('saluran')
        nomor_referensi = (cleaned_data.get('nomor_referensi') or '').strip()
        pesanan = self.pesanan

        if saluran == 'transfer' and not nomor_referensi:
            self.add_error('nomor_referensi', 'Nomor referensi transfer wajib diisi.')
        cleaned_data['nomor_referensi'] = nomor_referensi

        if jenis == 'booking_fee':
            if pesanan.status != 'menunggu_booking_fee' or pesanan.jenis_pembelian != 'booking':
                self.add_error('jenis', 'Booking Fee hanya dapat dicatat untuk pesanan Booking yang menunggu pembayaran.')
            if nominal is not None and nominal != pesanan.nominal_booking_fee:
                self.add_error('nominal', 'Nominal harus sama dengan Booking Fee pada pesanan.')
        elif jenis in ('dp', 'pelunasan'):
            pembayaran_dp_kredit = (
                jenis == 'dp'
                and pesanan.jenis_pembelian == 'beli_langsung'
                and pesanan.metode_pembayaran == 'kredit'
                and pesanan.status == 'menunggu_dp_kredit'
            )
            if not pembayaran_dp_kredit and not pesanan.booking_masih_berlaku():
                self.add_error('jenis', 'DP dan pelunasan hanya dapat dicatat selama masa booking aktif.')
            if nominal is not None and nominal > self.saldo:
                self.add_error('nominal', 'Nominal melebihi sisa pembayaran kendaraan.')
            if jenis == 'pelunasan' and nominal is not None and nominal != self.saldo:
                self.add_error('nominal', 'Nominal pelunasan harus sama dengan sisa pembayaran.')
            if pembayaran_dp_kredit and nominal is not None and nominal != pesanan.nominal_dp_kredit:
                self.add_error('nominal', 'DP kredit harus sama dengan 20% harga kendaraan.')
        elif jenis == 'angsuran':
            if not (
                pesanan.status == 'kredit_aktif'
                and pesanan.jenis_pembelian == 'beli_langsung'
                and pesanan.metode_pembayaran == 'kredit'
            ):
                self.add_error('jenis', 'Angsuran hanya dapat dicatat untuk kredit aktif.')
            elif nominal is not None and nominal != pesanan.nominal_angsuran_kredit_berikutnya():
                self.add_error(
                    'nominal',
                    'Angsuran harus 5% harga OTR atau sisa pokok untuk angsuran terakhir.',
                )
        return cleaned_data


class PermintaanPembatalanPesananForm(forms.Form):
    alasan = forms.CharField(
        label='Alasan pembatalan/refund',
        min_length=3,
        max_length=2000,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': '2000',
        }),
    )

    def clean_alasan(self):
        alasan = ' '.join((self.cleaned_data.get('alasan') or '').split())
        if not alasan:
            raise ValidationError('Alasan pembatalan wajib diisi.')
        return alasan


# ═══════════════════════════════════════════════════════════════════
# 13. FORM JADWAL CEK UNIT (O2O)
# ═══════════════════════════════════════════════════════════════════

PILIHAN_JAM_CEK_UNIT = [
    ('09:00', '09:00 WITA (Pagi)'),
    ('10:00', '10:00 WITA (Pagi)'),
    ('11:00', '11:00 WITA (Siang)'),
    ('13:00', '13:00 WITA (Siang)'),
    ('14:00', '14:00 WITA (Siang)'),
    ('15:00', '15:00 WITA (Sore)'),
    ('16:00', '16:00 WITA (Sore)'),
    ('17:00', '17:00 WITA (Sore)'),
]


class BookingCekUnitForm(forms.ModelForm):
    jam_cek_unit = forms.ChoiceField(
        choices=PILIHAN_JAM_CEK_UNIT,
        label="Waktu / Jam Kunjungan",
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = BookingCekUnit
        fields = [
            'nama_pemesan', 'no_whatsapp', 'email',
            'tanggal_cek_unit', 'jam_cek_unit',
            'opsi_delivery', 'alamat_pengantaran', 'catatan',
        ]
        widgets = {
            'nama_pemesan': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Nama lengkap Anda',
                'required': True,
            }),
            'no_whatsapp': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': '0812-3456-7890',
                'required': True,
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control',
                'placeholder': 'nama@email.com',
                'required': True,
            }),
            'tanggal_cek_unit': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
                'required': True,
            }),
            'opsi_delivery': forms.RadioSelect(attrs={
                'class': 'form-check-input',
            }),
            'alamat_pengantaran': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Alamat lengkap pengantaran towing di area Makassar...',
            }),
            'catatan': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Contoh: Mau cek kolong mobil di lift hidrolik, ajak mekanik pribadi, dll.',
            }),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user and user.is_authenticated:
            if not self.initial.get('nama_pemesan'):
                self.initial['nama_pemesan'] = user.get_full_name() or user.username
            if not self.initial.get('email'):
                self.initial['email'] = user.email
            if not self.initial.get('no_whatsapp') and getattr(user, 'no_whatsapp', None):
                self.initial['no_whatsapp'] = user.no_whatsapp

    def clean_no_whatsapp(self):
        nomor = self.cleaned_data.get('no_whatsapp')
        nomor_norm = normalisasi_whatsapp(nomor)
        validasi_whatsapp(nomor_norm)
        return nomor_norm

    def clean_tanggal_cek_unit(self):
        tanggal = self.cleaned_data.get('tanggal_cek_unit')
        if tanggal and tanggal < timezone.localdate():
            raise ValidationError('Tanggal cek unit tidak boleh di masa lalu.')
        return tanggal

    def clean(self):
        cleaned_data = super().clean()
        opsi = cleaned_data.get('opsi_delivery')
        alamat = (cleaned_data.get('alamat_pengantaran') or '').strip()
        if opsi == 'towing' and not alamat:
            self.add_error('alamat_pengantaran', 'Alamat pengantaran wajib diisi jika memilih layanan Towing ke Rumah.')
        return cleaned_data
