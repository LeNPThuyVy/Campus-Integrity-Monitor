<?php

declare(strict_types=1);

namespace App\Http\Controllers;

use Illuminate\View\View;

class AnalyticsController extends Controller
{
    public function index(): View
    {
        return view('analytics.index', [
            'pageTitle' => 'Phân tích & điều phối',
            'filterExtended' => false,
        ]);
    }
}
