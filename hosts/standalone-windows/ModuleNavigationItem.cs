using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace PackageTrace.Desktop;

public sealed class ModuleNavigationItem : RadioButton
{
    public static readonly DependencyProperty IconProperty = DependencyProperty.Register(
        nameof(Icon), typeof(Geometry), typeof(ModuleNavigationItem));

    public Geometry Icon
    {
        get => (Geometry)GetValue(IconProperty);
        set => SetValue(IconProperty, value);
    }
}
