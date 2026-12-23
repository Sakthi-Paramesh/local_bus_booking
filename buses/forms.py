from datetime import timedelta
from django import forms
from .models import Bus, BusFare, BusStop, Route, Schedule


class RouteForm(forms.ModelForm):
    duration_minutes = forms.IntegerField(
        min_value=5,
        max_value=1440,
        initial=60,
        label='Estimated Duration (minutes)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 50'}),
    )

    class Meta:
        model = Route
        fields = ['route_name', 'source', 'destination', 'distance', 'base_fare', 'is_active']
        widgets = {
            'route_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Mudhani to Virudhachalam'}),
            'source': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Starting Location'}),
            'destination': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Destination'}),
            'distance': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.1', 'placeholder': 'Distance (km)'}),
            'base_fare': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'placeholder': 'Fare (₹)'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.estimated_duration:
            self.fields['duration_minutes'].initial = int(self.instance.estimated_duration.total_seconds() // 60)

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.estimated_duration = timedelta(minutes=self.cleaned_data['duration_minutes'])
        if commit:
            instance.save()
        return instance


class BusStopForm(forms.ModelForm):
    class Meta:
        model = BusStop
        fields = ['stop_name', 'stop_order', 'arrival_time', 'departure_time', 'latitude', 'longitude']
        labels = {
            'stop_order': 'Sequence Number',
        }
        widgets = {
            'stop_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Village / Town / Bus Stop name'}),
            'stop_order': forms.NumberInput(attrs={'class': 'form-control', 'min': '1'}),
            'arrival_time': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'departure_time': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'latitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'placeholder': 'Optional'}),
            'longitude': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'placeholder': 'Optional'}),
        }


class BusForm(forms.ModelForm):
    class Meta:
        model = Bus
        fields = ['bus_number', 'bus_name', 'bus_type', 'total_seats', 'registration_number', 'is_active']
        widgets = {
            'bus_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. TN-31-N-4444'}),
            'bus_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Local Town Express'}),
            'bus_type': forms.Select(attrs={'class': 'form-select'}),
            'total_seats': forms.NumberInput(attrs={'class': 'form-control', 'min': '10', 'max': '80'}),
            'registration_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. TN-31-N-4444'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class ScheduleForm(forms.ModelForm):
    class Meta:
        model = Schedule
        fields = ['bus', 'travel_date', 'departure_time', 'arrival_time', 'fare', 'status', 'crowding_status', 'is_active']
        widgets = {
            'bus': forms.Select(attrs={'class': 'form-select'}),
            'travel_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'departure_time': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'arrival_time': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'fare': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'crowding_status': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class BusFareForm(forms.ModelForm):
    class Meta:
        model = BusFare
        fields = ['bus_type', 'from_stop', 'to_stop', 'fare_amount', 'notes']
        widgets = {
            'bus_type': forms.Select(attrs={'class': 'form-select'}),
            'from_stop': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'From stop (optional)'}),
            'to_stop': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'To stop (optional)'}),
            'fare_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5'}),
            'notes': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Express stage fare'}),
        }
