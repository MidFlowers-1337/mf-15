"""
表单定义
"""
from django import forms
from .models import Category, Supply, Reservation


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'description']
        labels = {
            'name': '分类名称',
            'description': '分类描述',
        }
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if not name:
            raise forms.ValidationError('分类名称不能为空')
        qs = Category.objects.filter(name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('该分类名称已存在')
        return name


class SupplyForm(forms.ModelForm):
    class Meta:
        model = Supply
        fields = ['item_code', 'name', 'category', 'specification', 'unit', 'quantity', 'safety_stock', 'location', 'description']
        labels = {
            'item_code': '物料编号',
            'name': '耗材名称',
            'category': '所属分类',
            'specification': '规格型号',
            'unit': '单位',
            'quantity': '当前库存',
            'safety_stock': '安全库存',
            'location': '存放位置',
            'description': '备注描述',
        }
        widgets = {
            'item_code': forms.TextInput(attrs={'class': 'form-control'}),
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-control'}),
            'specification': forms.TextInput(attrs={'class': 'form-control'}),
            'unit': forms.TextInput(attrs={'class': 'form-control'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': '0'}),
            'safety_stock': forms.NumberInput(attrs={'class': 'form-control', 'min': '0'}),
            'location': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def clean_item_code(self):
        item_code = self.cleaned_data['item_code'].strip()
        if not item_code:
            raise forms.ValidationError('物料编号不能为空')
        qs = Supply.objects.filter(item_code=item_code)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('该物料编号已存在')
        return item_code

    def clean_quantity(self):
        quantity = self.cleaned_data['quantity']
        if quantity < 0:
            raise forms.ValidationError('库存数量不能为负数')
        return quantity

    def clean_safety_stock(self):
        safety_stock = self.cleaned_data['safety_stock']
        if safety_stock < 0:
            raise forms.ValidationError('安全库存不能为负数')
        return safety_stock

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class ReservationForm(forms.ModelForm):
    class Meta:
        model = Reservation
        fields = ['quantity', 'purpose', 'expected_return_date']
        labels = {
            'quantity': '申请数量',
            'purpose': '用途说明',
            'expected_return_date': '预计归还日期（可选）',
        }
        widgets = {
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': '1'}),
            'purpose': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'expected_return_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

    def __init__(self, *args, supply=None, **kwargs):
        self.supply = supply
        super().__init__(*args, **kwargs)

    def clean_quantity(self):
        quantity = self.cleaned_data['quantity']
        if quantity <= 0:
            raise forms.ValidationError('申请数量必须大于0')
        if self.supply:
            available = self.supply.available_quantity
            if quantity > available:
                raise forms.ValidationError(f'申请数量超过可用库存，当前可用库存为 {available} {self.supply.unit}')
        return quantity


class ReviewForm(forms.Form):
    comment = forms.CharField(
        required=False,
        label='审批意见',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )


class CSVImportForm(forms.Form):
    csv_file = forms.FileField(
        label='选择CSV文件',
        help_text='CSV格式要求：表头必须包含 item_code, name, category, specification, unit, quantity, safety_stock, location, description',
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.csv'}),
    )


class SupplySearchForm(forms.Form):
    keyword = forms.CharField(
        required=False,
        label='关键词',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '搜索编号/名称/规格'}),
    )
    category = forms.ChoiceField(
        required=False,
        label='分类',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    low_stock_only = forms.BooleanField(
        required=False,
        label='仅显示低库存',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Category
        categories = [('', '全部分类')] + list(Category.objects.values_list('id', 'name'))
        self.fields['category'].choices = categories
