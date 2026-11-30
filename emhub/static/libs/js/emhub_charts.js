/**
 * Created by J.M. de la Rosa on 05/01/2022
 */


function create_hc_polar(charDivId, data, label, config){

    return new Highcharts.Chart({
        colors: [config.color],
        chart: {
            renderTo: charDivId,
            polar: true,
            margin: [0, 0, 0, 0],
            spacing: [0, 0, 0, 0],
            height: '70%',

            //type: 'scatter'
        },
        pane: {
            size: '70%',
        },
        exporting: {enabled: false},
        legend: {enabled: false},
        title: undefined,
        plotOptions: {
            series: {
                marker: {
                    radius: 2
                }
            }
        },
        subtitle: {
            align: 'left',
            text: label,
            x: 10,
        },
        xAxis: {
            tickInterval: 45,
            min: 0,
            max: 360,
            labels: {format: '{value}°'}
        },
         yAxis: {
            tickInterval: config.maxY/3,
            min: 0,
            max: config.maxY,
            labels: {format: '{value:.2f}'},
             opposite: true,
        },
        credits: {enabled: false},
        series: [{
            name: 'Points',
            data: data,
            type: 'scatter',
            groupPadding: 0,
            pointPadding: 0,
            pointPlacement: 'between'
        }]
    });
}

function create_hc_series(container, data, config) {
    // Points are sorted by x (acquisition time)
    function get_micIndex(x) {
        let n = data.length;
        if (n > 0 && x === data[n - 1][0])
            return n - 1;
        for (var i = 0; i < n - 1; ++i) {
            if (x >= data[i][0] && x <= data[i+1][0])
               return x - data[i][0] < data[i+1][0] - x ? i : i + 1;
        }
        return -1;
    }

    // Id to load the micrograph of a point (if the plot order is not the
    // micrographs table order, config.micIds maps it)
    function get_micId(micIndex) {
        return config.micIds ? config.micIds[micIndex] : micIndex + 1;
    }

    var mylabel = config.label;
    var mysuffix = config.suffix;

    // Create the chart
    return Highcharts.stockChart(container, {
        time: {
            useUTC: false
        },
        plotOptions: {
                // series: {
                //     turboThreshold: 0,
                // }
            },
        tooltip: {
                formatter: function() {
                    var micIndex = get_micIndex(this.x);
                    var tooltip = '';
                    if (micIndex >= 0) {
                        let gs = nonEmpty(session_data) ? session_data.gridsquares[micIndex] : '';
                        tooltip = '<span>' + gs + '</span><br/><br/>' +
                            '<b>Micrograph ' + get_micId(micIndex) + '</b><br/>' +
                            mylabel + ": " + data[micIndex][1].toFixed(2) + " " + mysuffix + '<br/>';
                    }
                    return tooltip;
                  }
            },
        colors: [config.color],
        chart: {
            events: {
                load: function () {
                }
            },
            zoomType: 'x',
        },
        rangeSelector: {
            buttons: [{
                type: 'hour',
                count: 1,
                text: '1h'
            }, {
                type: 'hour',
                count: 3,
                text: '3h'
            }, {
                type: 'hour',
                count: 6,
                text: '6h'
            }, {
                type: 'all',
                text: 'All'
            }],
            selected: 1,
            inputEnabled: false
        },
        xAxis: {
          plotLines: config.gsLines,
        },
        yAxis: {
            title: {
                text: config.label + " (" + config.suffix + ")",
            },
            opposite: false,
            min: config.minY,
            max: config.maxY,
            startOnTick: false,
            endOnTick: false
        },

        exporting: {enabled: false},
        legend: {enabled: false},
        title: undefined,
        series: [{
            name: config.label,
            id: "datapoints",
            data: data,
            point: {
                events: {
                    click: function () {
                        var micIndex = get_micIndex(this.x);
                        if (micIndex >= 0)
                            mic_card.loadMicData(get_micId(micIndex));
                    }
                }
            }

        }]
    });
} // function create_hc_series


function create_hc_defocus_series(containerId, data) {
    var config = {
        color: '#852999',
        label: 'Defocus',
        suffix: 'µm',
        minY: data.min * 0.9,
        maxY: data.max * 1.1, //Math.max(...data),
        gsLines: data.lines,
        micIds: data.micIds
    }
    return create_hc_series(containerId, data.points, config);
}


function create_hc_resolution_series(containerId, data) {
    var config = {
        color: '#EF9A53',
        label: 'Resolution',
        suffix: 'Å',
        minY: data.min * 0.9,
        maxY: data.max * 1.1,
        gsLines: data.lines,
        micIds: data.micIds
    }
    return create_hc_series(containerId, data.points, config);
}


function create_hc_defocus_histogram(containerId, data, percent) {
    const maxD = Math.max(...data);
    var config = {
        color: '#852999',
        label: 'Defocus',
        suffix: 'µm',
        maxX: Math.min(maxD, 4),
        binsNumber: 10,
        percent: percent
    }
    return create_hc_histogram(containerId, data, config);
}


function create_hc_resolution_histogram(containerId, data, percent) {
    const maxD = Math.max(...data);
    var config = {
        color: '#EF9A53',
        label: 'Resolution',
        suffix: 'Å',
        maxX: Math.min(maxD, 10),
        binsNumber: 20,
        percent: percent
    }
    return create_hc_histogram(containerId, data, config);
}


function create_hc_usage_series(container, config) {
    // Create the chart
    return Highcharts.stockChart(container, {
        time: {
            useUTC: false
        },
        plotOptions: {
                // series: {
                //     turboThreshold: 0,
                // }
            },
        tooltip: {

            },
        //colors: [config.color],
        chart: {
            zoomType: 'x',
        },
        rangeSelector: {
            buttons: [{
                type: 'hour',
                count: 1,
                text: '1h'
            }, {
                type: 'hour',
                count: 3,
                text: '3h'
            }, {
                type: 'hour',
                count: 6,
                text: '6h'
            }, {
                type: 'all',
                text: 'All'
            }],
            selected: 1,
            inputEnabled: false
        },
        xAxis: {
        },
        yAxis: {
            title: {
                text: config.labelY,
            },
            opposite: false,
           // min: config.minY,
           // max: config.maxY,
            startOnTick: false,
            endOnTick: false
        },

        exporting: {enabled: true},
        legend: {enabled: true},
        title: "Some title",
        series: config.series
        // series: [{
        //     name: config.label,
        //     id: "datapoints",
        //     data: data
        // }]
    });
} // function create_hc_series


function create_hc_histogram(containerId, data, config) {
    var h = getObjectValue(config, 'height', null);
    var s = getObjectValue(config, 'suffix', null);
    s = nonEmpty(s) ? `(${s})` : '';

    var chart = Highcharts.chart(containerId, {
        chart: {
            height: nonEmpty(h) ? h : config.percent + '%'
        },
        margin: [0, 0, 0, 0],
        spacing: [0, 0, 0, 0],
        exporting: {enabled: false},
        legend: {enabled: false},
        colors: [config.color],
        credits: {enabled: false},
      title: {
        text: ''
      },
      xAxis: [{
        title: {
          text: ''
        },
        alignTicks: false,
        opposite: false,
          max: 4
      }, {
        title: {
          text: config.label + s
        },
        alignTicks: true,
        opposite: false,
        max: config.maxX
      }],
      yAxis: [
        {
            title: {text: ''}
        },
        {
        title: {
          text: getObjectValue(config, 'labelY', 'Micrographs')
        },
        opposite: false,
        }],
      plotOptions: {
        histogram: {
          binsNumber: config.binsNumber
        }
      },
      series: [{
        name: config.label,
        type: 'histogram',
        xAxis: 1,
        yAxis: 1,
        baseSeries: 's1',
        zIndex: -1
      }, {
        name: '',
        type: 'scatter',
        data: data,
        visible: false,
        id: 's1',
        marker: {
          radius: 1.5
        }
      }]
    });
}


function create_hc_files_pie(containerId, filesData) {
    Highcharts.chart(containerId, {
    chart: {
        type: 'variablepie'
    },
    title: {
        text: 'Files count and size by extension'
    },
    tooltip: {
        headerFormat: '',
        pointFormat: '<span style="color:{point.color}">\u25CF</span> <b> {point.name}</b><br/>' +
            'Count: <b>{point.y}</b><br/>' +
            'Size: <b>{point.sizeH}</b><br/>'
    },
    series: [{
        minPointSize: 10,
        innerSize: '20%',
        zMin: 0,
        name: 'files',
        data: filesData

    }]
});
}


function create_hc_usage(containerId, chartType, usageData, drilldownData, args){
    // Create the chart
    var title = getObjectValue(args, 'title', '');
    var subtitle = getObjectValue(args, 'subtitle', '');

    Highcharts.chart(containerId, {
    chart: {
        type: chartType,
    },
    title: {
        text: title,
        align: 'left'
    },
    subtitle: {
        text: subtitle,
        align: 'left'
    },

    accessibility: {
        announceNewData: {
            enabled: true
        },
        point: {
            valueSuffix: '%'
        }
    },
    xAxis: {
            labels: {
                enabled: false
            }
        },
    plotOptions: {
        pie:{
            dataLabels: {
                enabled: true,
                //rotation: -90,
            },
            size: 300
        },
        series: {
            dataLabels: {
                enabled: true,
                //rotation: -90,
                format: '<span style="">{point.name}</span>: </br><b>{point.y:.2f}%</b>'
            }
        }
    },

    tooltip: {
        headerFormat: '<span style="font-size:11px">{series.name}</span><br>',
        pointFormat: '<span style="">{point.name}</span>: <b>{point.y:.2f}%</b> of total<br/>'
    },

    series: [
        {
            name: 'Usage',
            colorByPoint: true,
            data: usageData
        }
    ],
    drilldown: {
        series: drilldownData
    },
    exporting: {
        enabled: true,
        sourceWidth: 512,
        sourceHeight: 512,
        scale: 1,
    }
});
}


function create_hc_hourly(containerId, data, title, subtitle){
    var categories = [];
    for (var i = 0; i < data.length; ++i)
        categories.push('+' + (i+1));

    return Highcharts.chart(containerId, {
    chart: {
        type: 'column',

    },
    title: {
        text: title
    },
    subtitle: {
        text: subtitle
    },
    xAxis: {
        categories: categories,
     crosshair: false
    },
    yAxis: {
        min: 0,
        title: {
            text: 'Number of images'
        }
    },
    tooltip: {
        headerFormat: '<span style="font-size:10px">{point.key}</span><table>',
        pointFormat: '<tr><td style="padding:0"><b>{point.y:.1f} images</b></td></tr>',
        footerFormat: '</table>',
        shared: true,
        useHTML: true
    },
    plotOptions: {
        column: {
            pointPadding: 0.0,
            borderWidth: 0
        }
    },
    series: [{
        data: data
    }]
});
}  // function create_hc_hourly

function create_hc_scatter(containerId, data, config) {
    var series = [{
        name: 'series',
        id: 'series',
        marker: {
            symbol: 'circle'
        },
        data: data

    }];

    Highcharts.chart(containerId, {
        chart: {
            height: getObjectValue(config, 'height', null),
            type: 'scatter',
            zooming: {
                type: 'xy'
            }
        },
        credits: {enabled: false},
        title: {
            text: getObjectValue(config, 'title', '')
        },
        xAxis: {
            title: {text: ''},
            startOnTick: true,
            endOnTick: true,
            showLastLabel: true
        },
        yAxis: {
            title: {text: getObjectValue(config, 'labelY', '')}
        },
        legend: {
            enabled: false
        },
        plotOptions: {
            scatter: {
                marker: {
                    radius: 3.5,
                    symbol: 'circle',
                    states: {
                        hover: {
                            enabled: true,
                            lineColor: 'rgb(100,100,100)'
                        }
                    }
                },
                states: {
                    hover: {
                        marker: {
                            enabled: false
                        }
                    }
                }
            },
            series: {
                cursor: 'pointer',
                color: getObjectValue(config, 'color', ''),
                point: {
                    events: {
                        click: function () {
                            if (nonEmpty(config.onclick)) {
                                config.onclick(this);
                            }
                        }
                    }
                }
        }
        },
        tooltip: {
            pointFormat: 'Index: {point.x} <br/> Particles: {point.y} <br/> Defocus: {point.defocus}'
        },
        series
    });
}

function create_hc_columns(containerId, config){
    /* Optional config keys: drilldown (Highcharts drilldown options,
     * then points are expected to have a 'name' and xAxis is 'category'),
     * valueSuffix, valueDecimals */
    var xAxis = {crosshair: true};
    if (config.drilldown)
        xAxis.type = 'category';
    else
        xAxis.categories = config.categories;

    var chartConfig = {
        chart: {
            type: 'column'
        },
        title: {
            text: config.title
        },
        xAxis: xAxis,
        yAxis: {
            min: 0,
            title: {
                text: config.labelY
            }
        },
        tooltip: {
            valueSuffix: config.valueSuffix || ' (minutes)',
            valueDecimals: config.valueDecimals
        },
        plotOptions: {
            column: {
                pointPadding: 0.2,
                borderWidth: 0
            }
        },
        series: config.series
    };

    if (config.drilldown)
        chartConfig.drilldown = config.drilldown;

    return Highcharts.chart(containerId, chartConfig);
} // function create_hc_columns

function create_hc_vcolumns(containerId, config){

    return Highcharts.chart(containerId, {
        chart: {
            type: 'bar'
        },
        title: {
            text: config.title || 'Usage by users'
        },
        xAxis: {
            categories: config.categories,
            title: {
                text: null
            },
            gridLineWidth: 1,
            lineWidth: 0,
        },
        yAxis: {
            min: 0,
            gridLineWidth: 0,
            labels: {
                enabled: false
            },
            title: {text: null}
        },
        plotOptions: {
            bar: {
                //borderRadius: '50%',
                dataLabels: {
                    enabled: true
                },
                groupPadding: 0.1
            },
            series: {
                events: {
                    // Optional handler when a series is shown/hidden
                    legendItemClick: config.legendItemClick
                }
            }
        },
        legend: {
            layout: 'vertical',
            align: 'right',
            verticalAlign: 'bottom',
            x: -20,
            y: -60,
            floating: true,
            borderWidth: 1,
            backgroundColor: 'var(--highcharts-background-color, #ffffff)',
            shadow: true
        },
        credits: {
            enabled: false
        },
        series: config.series,
    });
} // function create_hc_vcolumns



/* Draw the micrograph images with coordinates(optional) */
function drawMicrograph(containerId, micrograph, drawValue) {
    var canvas = document.getElementById(containerId);
    var ctx = canvas.getContext("2d");

    var image = new Image();
    let imageLoaded = false;

    image.onload = function() {
        imageLoaded = true;
        draw();
    };

    // JPEG (cached thumbnails, base64 starts with /9j/) or PNG
    const imgType = micrograph.thumbnail.startsWith('/9j/') ? 'jpeg' : 'png';
    image.src = 'data:image/' + imgType + ';base64,' + micrograph.thumbnail;

    let ruler = getObjectValue(micrograph, 'ruler', null);

    // Variables related to the ruler
    // let points = [];
    // let draggingPoint = null;
    // let ruler.draggingCenter = false;
    // let isMeasuring = false;
    const pixelSizeInAngstroms = 1.32;

    function draw(tempPoint = null) {
        if (canvas.height != image.height) {
            let image_ratio = image.width / parseFloat(image.height);

            canvas.width = image.width;
            canvas.height = canvas.width / image_ratio;
            //canvas.width = image.width;
            //canvas_ratio = canvas.width / parseFloat(canvas.height);

        }
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        let canvas_image_ratio = canvas.width / parseFloat(image.width);
        ctx.drawImage(image, 0, 0, canvas.width, canvas.height);

        drawPoints(canvas_image_ratio);

        if (ruler != null)
            drawRuler(tempPoint);
    }

    function drawPoints(canvas_image_ratio) {
        if (drawValue === 'none' || micrograph.coordinates.length == 0)
            return;

        ctx.fillStyle = '#00ff00';
        ctx.strokeStyle = '#00ff00';

        // Adjust the scale of the coordinates taking into account two factors:
        // 1) scale between the original micrograph and the thumbnail size
        // 2) scale between the thumbnail and the canvas size
        var scale =  canvas_image_ratio * parseFloat(micrograph.pixelSize) / (micrograph.thumbnailPixelSize);
        var coords = micrograph.coordinates;

        for (var i = 0; i < coords.length; ++i){
            var x = Math.round(coords[i][0] * scale);
            var y = Math.round(coords[i][1] * scale);
            ctx.beginPath();
            if (drawValue === 'circle') {
                ctx.arc(x, y, 10, 0, 2 * Math.PI);
                ctx.stroke();
            }
            else {
                ctx.arc(x, y, 2, 0, 2 * Math.PI);
                ctx.fill();
            }
        }
    } // function drawPoints

    canvas.addEventListener('mousedown', (e) => {
      const { offsetX: x, offsetY: y } = e;

      if (ruler.points.length === 2) {
        const center = getCenter(ruler.points[0], ruler.points[1]);

        if (x >= center.x - 5 && x <= center.x + 5 &&
            y >= center.y - 5 && y <= center.y + 5) {
          ruler.draggingCenter = true;
          return;
        }

        for (let i = 0; i < ruler.points.length; i++) {
          if (distance({ x, y }, ruler.points[i]) < 10) {
            ruler.draggingPoint = i;
            return;
          }
        }
        return;
      }

      if (!ruler.isMeasuring) {
        ruler.points = [{ x, y }];
        ruler.isMeasuring = true;
      } else {
        ruler.points.push({ x, y });
        ruler.isMeasuring = false;
        draw();
      }
    });

    canvas.addEventListener('mousemove', (e) => {
        const { offsetX: x, offsetY: y } = e;



          let hovering = false;
          if (ruler.points.length === 2) {

            const center = getCenter(ruler.points[0], ruler.points[1]);
            if (x >= center.x - 5 && x <= center.x + 5 &&
                y >= center.y - 5 && y <= center.y + 5) {
              hovering = true;
              canvas.style.cursor = 'grab';
            } else {
              for (let i = 0; i < ruler.points.length; i++) {
                if (distance({ x, y }, ruler.points[i]) < 10) {
                  hovering = true;
                  canvas.style.cursor = 'grab';
                  break;
                }
              }
            }
          }

          if (!hovering && !ruler.draggingPoint && !ruler.draggingCenter) {
            canvas.style.cursor = ruler.isMeasuring ? 'crosshair' : 'default';
          }

          if (ruler.draggingPoint !== null) {
            ruler.points[ruler.draggingPoint] = { x, y };
            draw();
            return;
          }

          if (ruler.draggingCenter) {
            const dx = x - getCenter(ruler.points[0], ruler.points[1]).x;
            const dy = y - getCenter(ruler.points[0], ruler.points[1]).y;
            ruler.points = ruler.points.map(p => ({ x: p.x + dx, y: p.y + dy }));
            draw();
            return;
          }

          if (ruler.isMeasuring && ruler.points.length === 1) {
            draw({ x, y });
          }
    });

    canvas.addEventListener('mouseup', () => {
      ruler.draggingPoint = null;
      ruler.draggingCenter = false;

      let distA = ruler.distPx * pixelSizeInAngstroms;

      // Update the distance text label
        $(`#${ruler.textId}`).text(`Ruler: ${ruler.distPx.toFixed(2)} px / ${distA.toFixed(2)} Å`);
    });

    // if (nonEmpty(ruler.clearId)) {
    //     $(`#${ruler.clearId}`).on('click', function (){
    //             ruler.points = [];
    //         ruler.isMeasuring = false;
    //         ruler.draggingPoint = null;
    //         ruler.draggingCenter = false;
    //             $(`#${ruler.textId}`).text('Ruler: click to activate');
    //         draw();
    //     })
    // }

    // clearBtn.addEventListener('click', () => {
    //
    // });

    function drawRuler(tempPoint = null) {
      if (!imageLoaded) return;

      if (ruler.points.length === 0) return;

      const p1 = ruler.points[0];
      const p2 = tempPoint || ruler.points[1];

      if (!p2) return;

      // Draw ruler line
      ctx.beginPath();
      ctx.moveTo(p1.x, p1.y);
      ctx.lineTo(p2.x, p2.y);
      ctx.strokeStyle = 'red';
      ctx.lineWidth = 2;
      ctx.stroke();

      // Draw endpoint handles
      [p1, p2].forEach(p => {
        ctx.beginPath();
        ctx.arc(p.x, p.y, 5, 0, Math.PI * 2);
        ctx.fillStyle = 'blue';
        ctx.fill();
      });

      // Draw center handle as a rectangle
      const center = getCenter(p1, p2);
      const rectSizeX = 8;
      const rectSizeY = 8;
      ctx.fillStyle = '#00bfff';
      ctx.fillRect(center.x - rectSizeX / 2, center.y - rectSizeY / 2, rectSizeX, rectSizeY);

      // Draw distance labels
      ruler.distPx = distance(p1, p2);
      //const distA = distPx * pixelSizeInAngstroms;

      // Uncomment the follow to draw the text in the image
      // ctx.font = '16px Arial';
      // ctx.fillStyle = 'white';
      // ctx.fillText(`${distPx.toFixed(2)} px`, center.x + 12, center.y - 20);
      // ctx.fillStyle = 'limegreen';
      // ctx.fillText(`${distA.toFixed(2)} Å`, center.x + 12, center.y);
    }

    function distance(p1, p2) {
      return Math.sqrt((p1.x - p2.x) ** 2 + (p1.y - p2.y) ** 2);
    }

    function getCenter(p1, p2) {
      return {
        x: (p1.x + p2.x) / 2,
        y: (p1.y + p2.y) / 2
      };
    }

}

function nothing(){
}

function drawClasses2d(containerId, classes, showSel, run_id){
    var container = document.getElementById(containerId);

    var imgSelHtml = `<div class="row" id="${containerId}SelRow" >`;
    var imgUnselHtml = `<div class="row" id="${containerId}UnselRow" >`;
    var totalClasses = classes.length;
    var totalImages = 0;
    var selClasses = 0;
    var selImages = 0;

    for (var cls2d of classes) {
        var borderColor = 'transparent';
        //
        // if (showSel && cls2d.sel)
        //     borderColor = 'limegreen';

        cls2d.sel = cls2d.selected && cls2d.size > 0;
        var boxStr = '<div class="class_box" style="padding: 3px; min-width: 90px;" '
        boxStr += `data-id="${cls2d.id}" data-size="${cls2d.size}" data-sel="${cls2d.sel}" >`;

        var imgStr = '<img width="100px" ';
        //imgStr += `onclick=classClicked(this) `

        imgStr += 'src="data:image/png;base64,' + cls2d.average + '" style="border: solid 3px ' + borderColor + ';">';
        let infoStr = '<p class="text-muted mb-0"><small>size: ' + cls2d.size + ', id: ' + cls2d.id + '</small></p>';
        boxStr +=  imgStr + infoStr + '</div>';
        if (cls2d.sel) {
            imgSelHtml += boxStr;
            selClasses += 1;
            selImages += cls2d.size;
        }
        else
            imgUnselHtml += boxStr;
        totalImages += cls2d.size;
    }

    imgSelHtml += '</div>';
    imgUnselHtml += '</div>';

    var headerHtml = selectionLabel('Total:', totalClasses, totalImages, false);
    var selHtml = `<div class="row"><div class="col-12 mt-3" id="${containerId}SelLabel" >Selected: </div></div>`;
    var unselHtml = `<div class="row"><div class="col-12  mt-3" id="${containerId}UnselLabel" >Unselected: </div></div>`;
    var buttonInvert = `<a href="javascript:nothing()" id="${containerId}Invert" class="col-12 btn btn-outline-dark btn-sm mr-2 mt-5"><i class="fas fa-exchange-alt"></i> Invert Select </a>`;
    var buttonSave = `<a  href="javascript:nothing()" class="col-12 btn btn-outline-dark btn-sm mt-5" role="button" id="${containerId}Save"><i class="fas fa-save"></i> Save Selection </a>`;

    var html = `<div class="row col-12 m-0 p-0">`;
    html += `<div class="col-12">${headerHtml}</div>`;
    html += `<div class="col-6">${selHtml}</div>`;
    html += `<div class="col-1"></div>`;
    html += `<div class="col-5">${unselHtml}</div>`;
    html += `<div class="col-6">${imgSelHtml}</div>`;
    html += `<div class="col-1">${buttonInvert} ${buttonSave}</div>`;
    html += `<div class="col-5">${imgUnselHtml}</div>`;
    html += '</div>'

    container.innerHTML = html;
    updateSelectionLabels();

    $(`#${containerId}Invert`).on('click', function (){
        $('.class_box').each(function (i){
            invertClass(this);
        });
        updateSelectionLabels();
    });

    $(`#${containerId}Save`).on('click', function (){
        var selected = [];
       $('.class_box').each(function (i){
            if ($(this).data('sel'))
                selected.push(parseInt($(this).data('id')));
        });
       session_saveSelection2D(run_id, selected);
    })


    $('.class_box').on('click', function (e) {
        invertClass(this);
        updateSelectionLabels();
    });

    function invertClass(box) {
        let selected = $(box).data('sel');
        let suffix = selected ? 'Unsel' : 'Sel';
        $(box).appendTo(`#${containerId}${suffix}Row`);
        let sign = selected ? -1 : 1;
        selClasses += sign;
        selImages += sign * $(box).data('size');
        $(box).data('sel', !selected);  // Invert selection
    }

    function selectionLabel(label, nClasses, nImages, percent) {
        var label = `<label>${label} <strong>${nClasses}</strong> classes from <strong>${nImages}</strong> particles</label>`;
        if (percent) {
            let p = nImages * 100 / totalImages;
            label += ` (${p.toFixed(2)} %)`;
        }
        return label;
    }
    function updateSelectionLabels(){
        //let selLabel = '<font color="green" weight="bold">Selected</font>'
        let selLabel = '<span class="badge mr-2" style="background: green; color: #fff;">Selected</span>';
        let unselLabel = '<span class="badge mr-2" style="background: red; color: #fff;">Unselected</span>';
        $(`#${containerId}SelLabel`).html(selectionLabel(selLabel, selClasses, selImages, true));
        let unselClasses = totalClasses - selClasses;
        let unselImages =  totalImages - selImages;
        $(`#${containerId}UnselLabel`).html(selectionLabel(unselLabel, unselClasses, unselImages, true));
    }
}

function drawVolData(containerId, volSlices){
    var container = document.getElementById(containerId);
    console.log("Drawing volume slices: " + containerId);
    if (nonEmpty(container)) {
        var imgStr, infoStr = null;
        var html = '<div class="col-12 row">';

        for (const [sliceIndex, sliceImg] of Object.entries(volSlices)) {
            imgStr = '<img src="data:image/png;base64,' + sliceImg + '" style="border: solid 3px; width: 100px">';
            infoStr = '<p class="text-muted mb-0"><small>' + sliceIndex + '</small></p>';
            html += '<div style="padding: 1px; min-width: 100px;">' + imgStr + infoStr + '</div>';
        }
        container.innerHTML = html + '</div>';
    } else {
        showError("Container with Id " + containerId + " does not exist");
    }
}



class Overlay {
    constructor(containerId) {
        this.container = document.getElementById(containerId);
        this.text_div = document.getElementById(containerId + '_text');
    }

    show(msg) {
        this.text_div.innerHTML = msg;
        this.container.style.display = "flex";
    }

    hide(){
        this.container.style.display = "none";
    }
}


class Card {
    constructor(containerId) {
        this.containerId = containerId;
        this.container = document.getElementById(containerId);
    }

    id(suffix) {
        return this.containerId + '_' + suffix;
    }

    jid(suffix) {
        return '#' + this.id(suffix)
    }
} // class Card


class ImageSliderCard extends Card {
    constructor(containerId, slices, config) {
        super(containerId);
        let self = this;
        this.indexes = [];
        this.slices = slices;
        this.slider_prefix = getObjectValue(config, 'slider_prefix', '');
        this.cooordinates = config.coordinates
        this.ruler = this.createRuler();

        for (const [sliceIndex, sliceImg] of Object.entries(slices)) {
            this.indexes.push(sliceIndex);
        }
        const N = this.indexes.length;

        let slider_ontop = getObjectValue(config, 'slider_ontop', false);

        // Use inline-block wrapper so container shrinks to canvas size
        // and slider width matches the canvas
        var figureHtml = '<figure class="figure mb-2" style="margin: 0; padding: 0; display: block;">';
        figureHtml += `<canvas id="${this.id('canvas')}" style="display: block;"></canvas>`;
        figureHtml += '</figure>';

        var sliderHtml = `<div id="${this.id('slider_row')}" style="width: 100%;">`;
        sliderHtml += `<input id="${this.id('slider_input')}" type="range" min="0" value="0" max="${N - 1}" step="1" style="width: 100%;">`;
        sliderHtml += `<div class="d-flex justify-content-between" style="font-size: 0.85em;">`;
        sliderHtml += `<span id="${this.id('image_dim_text')}"></span>`;
        sliderHtml += `<span id="${this.id('slider_text')}"></span>`;
        //sliderHtml += `<span id="${this.id('ruler_text')}">Ruler: click to activate</span>`;
        //sliderHtml += `<span id="${this.id('ruler_clear')}"><a><i class="fa fa-eraser"></i></a></span>`;
        sliderHtml += '</div></div>';

        var bodyHtml = slider_ontop ? `${sliderHtml}${figureHtml}` : `${figureHtml}${sliderHtml}`;
        var html = `<div style="display: inline-block;">${bodyHtml}</div>`;

        this.container.innerHTML = html;

        $(this.jid('slider_input')).on("input", function() {
            self.setSlice($(this).val());
        });

        let initialSlice = getObjectValue(config, 'initial_slice', Math.floor(N / 2));
        this.setSlice(initialSlice);

    }

    /* Create ruler object with properties to draw the ruler
    on the image
     */
    createRuler() {
        return {
            points: [],
            draggingPoint: null,
            draggingCenter: false,
            isMeasuring: false,
            textId: this.id('ruler_text'),
            clearId: this.id('ruler_clear')
        }
    }

    setSlice(sliceIndex) {
        $(this.jid('slider_input')).val(sliceIndex);
        const sliceNumber = this.indexes[sliceIndex];
        const sliceImg = this.slices[sliceNumber];
        //var img = document.getElementById(this.id('image'));
        //img.src = "data:image/png;base64, " + sliceImg;
        var coords = [];
        if (nonEmpty(this.cooordinates)) {
            let z = this.cooordinates.z;
            let x = this.cooordinates.x;
            let y = this.cooordinates.y;
            for (var i = 0; i < z.length; i++) {
                if (Math.abs(z[i] - sliceNumber) <= 10) {
                    coords.push([x[i], y[i]])
                }
            }
        }
        drawMicrograph(this.id('canvas'), {
            thumbnail: sliceImg,
            pixelSize: 1,
            thumbnailPixelSize: 1,
            coordinates: coords,
            ruler: this.ruler
        })
        $(this.jid('slider_text')).text(this.slider_prefix + sliceNumber);
    }
}

class VolumeSliderCard extends Card {
    constructor(containerId, slices, config) {
        super(containerId);
        let self = this;
        this.slices = slices;
        const slice_dim = getObjectValue(config, 'slice_dim', 128);
        const width = Math.floor(slice_dim * 2);

        const minWidth = 3 * width;
        var html = '<div class="row m-0 p-0">';
        const styleStrX = 'background-color:blue';  //'" style="width: ' + width + 'px">';
        const styleStrY = 'background-color:green';  //'" style="width: ' + width + 'px">';
        const styleStrZ = 'background-color:red';  //'" style="width: ' + width + 'px">';
        html = '<div class="row col-12">'
        html += `<div id="${this.id('slider_y')}" ${styleStrY}></div>`;
        html += '</div>';
        
        html += '<div class="row col-12 mt-3">'
        html += `<div class="mr-4" id="${this.id('slider_z')}" ${styleStrZ}></div>`;
        
        html += `<div id="${this.id('slider_x')}" ${styleStrX}></div>`;
        html += '</div>';

        this.container.innerHTML = html;

        if (nonEmpty(slices.y)) {
            this.isy = new ImageSliderCard(this.id('slider_y'), slices.y, {
                slider_prefix: 'Y slice: ',
                slice_dim: slice_dim,
                coordinates: [],
                slider_ontop: true
            });
        }
        if (nonEmpty(slices.z)) {
            this.isz = new ImageSliderCard(this.id('slider_z'), slices.z, {
                slider_prefix: 'Z slice: ',
                slice_dim: slice_dim,
                coordinates: config.coordinates
            });
        }
        if (nonEmpty(slices.x)) {
            this.isx = new ImageSliderCard(this.id('slider_x'), slices.x, {
                slider_prefix: 'X slice: ',
                slice_dim: slice_dim,
                coordinates: [] //config.coordinates
            });
        }

        // this.isy = new ImageSliderCard(this.id('slider-y'), slices.y,
        //     {slider_prefix: 'Y slice: ', slice_dim: slice_dim});
        // this.isx = new ImageSliderCard(this.id('slider-x'), slices.x,
        //     {slider_prefix: 'X slice: ', slice_dim: slice_dim});

    }
}


function createVolume(array, dimensions) {

    //volComp.autoView();

    console.log(surface.getParameters());
}


function renderVolume3D(containerId, arrayJson, dimensions) {
    //var data = JSON.parse(dataJson);
    var array = new Uint8Array(atob(arrayJson).split("").map(function (c) {
            return c.charCodeAt(0);
        }));
        const nx = dimensions[0], ny = dimensions[1], nz = dimensions[2];
        const cx = nx / 2, cy = ny / 2, cz = nz / 2;
        var volume = new NGL.Volume("volume", '', array, nx, ny, nz);
        var stage = new NGL.Stage(containerId);
        var volComp = stage.addComponentFromObject(volume);
        var surface = volComp.addRepresentation("surface",
            {isolevelType: 'value', isolevel: 180});
        volComp.setPosition([-cx, -cy, -cz]);

        const sliderId = '#' + containerId + "_slider";

        $(sliderId).val(surface.getParameters()['isolevel']);
        $(sliderId).on("input", function() {
            surface.setParameters({isolevel: parseInt($(this).val())});
        });
} // function renderVolume3D



class MicrographCard extends Card {
    constructor(containerId, params, gsCard) {
        super(containerId);
        this.overlay = new Overlay(this.id('overlay'));
        this.gsCard = gsCard;
        // Parameters used to load the micrograph data
        this.params = params;
        let self = this;

        // Bind enter key with micrograph number input
        $(self.jid('mic_id')).on('keyup', function (e) {
            if (e.key === 'Enter' || e.keyCode === 13) {
                self.loadMicData($(self.jid('mic_id')).val());
            }
        });

        $(self.jid('mic_left')).on('click', function (e) {
           self.loadMicData(parseInt($(self.jid('mic_id')).val()) - 1);
        });
        $(self.jid('mic_right')).on('click', function (e) {
            self.loadMicData(parseInt($(self.jid('mic_id')).val()) + 1);
        });

        // Bind to on/off coordinates display
        // $(self.jid('show_particles')).change(function() {
        //     self.drawMicrograph();
        // });

        if (self.contains('particles')) {
            $('input[name="' + self.id('pts_switch') + '"]').change(function () {
                self.drawMicrograph();
            })
        }

    }

    /* Check if the card has an element with that id */
    contains(elementId) {
        return $(this.jid(elementId)).length > 0;
    }

    drawMicrograph() {
        let value= this.contains('particles') ? $('input[name="' + this.id('pts_switch') + '"]:checked').val() : 'none';
        drawMicrograph(this.id('mic_canvas'), this.micrograph, value);
    }

    loadMicData(micId, doneCallback) {
        let self = this;
        let t = new Timer()

        $(this.jid('mic_id')).val(micId);

        this.overlay.show("Loading Micrograph " + micId + " ...");

        this.params.mic_id = micId;

        var requestMicThumb = $.ajax({
            url: Api.urls.get_mic_data,
            type: "POST",
            data: this.params,
            dataType: "json"
           // contentType: "img/png"
        });

        requestMicThumb.done(function(data) {
            micrograph = {
                thumbnail: data['micThumbData'],
                coordinates: data['coordinates'],
                pixelSize: data['pixelSize'],
                thumbnailPixelSize: data['micThumbPixelSize']
            };
            self.micrograph = micrograph;

            self.drawMicrograph()

            if (nonEmpty(self.gsCard)) {
                self.gsCard.loadData(data.gridSquare);
            }

            if (data.psdData) {
                $(self.jid('img_psd')).attr('src', 'data:image/png;base64,' + data.psdData);
            }
            else
                $(self.jid('img_psd')).hide();

            function setLabel(containerId, value){
                var elem = document.getElementById(containerId);
                var parts = elem.innerHTML.split(":");
                elem.innerHTML = parts[0] + ": " + value;
            }

            let compact = $(self.jid('compact')).val();

            if (compact === 'False') {
                $(self.jid('mic_defocus_u')).text(data['ctfDefocusU']);
                $(self.jid('mic_defocus_v')).text(data['ctfDefocusV']);
                $(self.jid('mic_defocus_angle')).text(data['ctfDefocusAngle']);
                $(self.jid('mic_astigmatism')).text(data['ctfAstigmatism']);
                if (self.contains('ctf_plot') && nonEmpty(data['ctfPlot']))
                    create_pl_ctfplot(self.id('ctf_plot'), data['ctfPlot']);
            }
            else {
                let uva = data['ctfDefocusU'] + ', ' + data['ctfDefocusV'] + ', ' + data['ctfDefocusAngle'];
                $(self.jid('mic_defocus_uva')).text(uva);
            }

            $(self.jid('mic_resolution')).text(data['ctfResolution']);

            if (self.contains('particles'))
                $(self.jid('particles')).val(micrograph.coordinates.length);

            self.overlay.hide();

             //$(self.jid('testing')).text(compact);

            if (doneCallback)
                doneCallback();
        });

        requestMicThumb.fail(function(jqXHR, textStatus) {
          alert( "Request failed: " + textStatus );
        });
    }
}


class GridSquareCard extends Card {
    constructor(containerId) {
        super(containerId);
        this.overlay = new Overlay(this.id('overlay'));
        this.last = null;
    }

    loadData(gridSquare) {
        // Do not load if it is the same GridSquare
        if (gridSquare == this.last)
            return;

        let self = this;
        var attrs = {session_id: session_id, gsId: gridSquare};
        this.last = gridSquare;
        this.overlay.show('Loading ' + gridSquare);

        var requestMicImg = $.ajax({
            url: Api.urls.get_micrograph_gridsquare,
            type: "POST",
            data: attrs,
            dataType: "json"
        });

        requestMicImg.done(function(data) {
            if (data.gridSquare.thumbnail) {
                $(self.jid('name')).text(gridSquare);
                $(self.jid('micrographs')).text(data.defocus.length);
                $(self.jid('particles')).text(data.particles);
                $(self.jid('image')).attr('src', 'data:image/png;base64,' + data.gridSquare.thumbnail);
                // Histograms are side by side or stacked (when the card is narrow),
                // keep them short when they take the whole card width
                let histW = $(self.jid('defocus_hist')).width();
                let percent = histW > 220 ? 50 : 80;
                create_hc_defocus_histogram(self.id('defocus_hist'), data.defocus, percent);
                create_hc_resolution_histogram(self.id('resolution_hist'), data.resolution, percent);
            }
            self.overlay.hide();
        });

        requestMicImg.fail(function(jqXHR, textStatus) {
          alert("GridSquare request failed: " + textStatus );
          self.overlay.hide();
        });
    }

}  // class GridSquareCard


class AsvSliceCard extends Card {
    constructor(containerId) {
        super(containerId);
        this.overlay = new Overlay(this.id('overlay'));
        this.slice = null;
    }

    loadData(slice) {
        // Do not load if it is the same Slice
        let index = slice.index;
        if (this.slice != null && index == this.slice.index)
            return;

        let self = this;
        this.slice = slice;
        this.overlay.show(`Loading slice ${slice.index}`);

        var requestImg = $.ajax({
            url: Api.urls.get_image,
            type: "POST",
            data: {file_path: slice.file_path, max_size: 512},
            dataType: "json"
        });

        requestImg.done(function(data) {
            if (data.src) {
                $(self.jid('image')).attr('src', data.src);
            }
            self.overlay.hide();
        });

        requestImg.fail(function(jqXHR, textStatus) {
          alert("Slices failed to load, error: " + textStatus );
          self.overlay.hide();
        });
    }

}  // class AsvSliceCard

class PlotCard extends Card {
    constructor(containerId, dataDict) {
        super(containerId);
        let self = this;
        this.dataDict = dataDict;
        this.points = null;
        this.set_default('labelX-select', 'default_x')
        this.set_default('labelY-select', 'default_y')
        this.set_default('labelColor-select', 'default_color')

         $(this.jid('update-plots-btn')).on('click', function (e) {
            self.makePlots();
         });
    }

    set_default(selectId, valueKey){
        let value = this.dataDict[valueKey]
        if (nonEmpty(value)) {
            $(this.jid(selectId)).selectpicker('val', value);
        }
    }
    makePlots() {
        //$('#update-plots-btn').toggleClass('btn-dark btn-outline-dark');
        let self = this;
        let label_x = $(this.jid('labelX-select')).selectpicker('val');
        let data_x = this.dataDict[label_x].data;

        let label_y = $(this.jid('labelY-select')).selectpicker('val');
        let data_y = this.dataDict[label_y].data;

        let label_color = $(this.jid('labelColor-select')).selectpicker('val');
        let data_color = this.dataDict[label_color].data;

        let colorscale = [[0.0, '#440154'], [0.1111111111111111,
                                            '#482878'], [0.2222222222222222,
                                            '#3e4989'], [0.3333333333333333,
                                            '#31688e'], [0.4444444444444444,
                                            '#26828e'], [0.5555555555555556,
                                            '#1f9e89'], [0.6666666666666666,
                                            '#35b779'], [0.7777777777777778,
                                            '#6ece58'], [0.8888888888888888,
                                            '#b5de2b'], [1.0, '#fde725']];
        var data = [
            {'fillcolor': 'white',
                  'marker': {'color': data_color,
                             'colorscale': 'Portland',
                             'opacity': 0.75,
                                'size': 10,
                             'showscale': true},
                  'mode': 'markers',
                  'type': 'scattergl',
                  'x': data_x,
                  'y': data_y },
             {'marker': {'color': 'cornflowerblue', 'opacity': 0.5},
              'name': label_x,
              'type': 'violin',
              'x': data_x,
              'yaxis': 'y2'},
             {'marker': {'color': 'cornflowerblue', 'opacity': 0.5},
              'name': label_y,
              'type': 'violin',
              'xaxis': 'x2',
              'y': data_y}
        ];

        var layout = {'bargap': 0,
           'hovermode': 'closest',
           'margin': {'t': 50, 'l': 0, 'r': 0},
           'autosize': true,
           'plot_bgcolor': 'rgba(0,0,0,0)',
           'showlegend': false,
           'template': '...',
           'xaxis': {'domain': [0, 0.85], 'gridcolor': '#CBCBCB', 'title': {'text': label_x}, 'zeroline': true},
           'xaxis2': {'domain': [0.85, 1], 'showgrid': true, 'zeroline': false},
           'yaxis': {'domain': [0, 0.85],
                     'gridcolor': '#CBCBCB',
                     'title': {'text': label_y},
                     'zeroline': true},
           'yaxis2': {'domain': [0.85, 1], 'showgrid': true, 'zeroline': false}};

        Plotly.newPlot(self.id('plotDiv'), data, layout);
        let graphDiv = document.getElementById(self.id('plotDiv'));

        graphDiv.on('plotly_selected', function(eventData) {
            if (!eventData) {
                $('#selection-label').text("No points selected.");
                $(self.jid('export-btn')).hide();
                return;
            }
            self.points = eventData.points;
            $(self.jid('selection-label')).html("Selected <label style='color: firebrick; font-size: medium;'>" + self.points.length + "</label> points")
            $(self.jid('export-btn')).show();
        });

        graphDiv.on('plotly_doubleclick', function(eventData) {
            alert('click');
        });

        graphDiv.on('plotly_click', function(eventData) {
            let index = eventData.points[0].pointNumber;
            if (self.onPointClick) {
                self.onPointClick(index);
            }
            //
        });

    }

}  // class GridSquareCard

/* --------------------------- Session Live functions ------------------------*/
function session_saveSelection2D(run_id, selection){
    return session_getData({
        result: 'classes2d',
        run_id: run_id,
        selection: selection
    });
}

function session_getData2D(run_id){
    overlay_2d.show("Loading Class2D, run " + run_id);
    return session_getData({result: 'classes2d', run_id: run_id})
}

function session_getData(attrs) {
    // Update template values
    attrs.session_id = session_id;
    var ajaxContent = $.ajax({
        url: Api.urls.get_session_data,
        type: "POST",
        contentType: 'application/json; charset=utf-8',
        data: JSON.stringify({attrs: attrs}),
        dataType: "json"
    });

    ajaxContent.done(
        function (jsonResponse) {
            var error = null;

            if ('error' in jsonResponse) {
                error = jsonResponse.error;
            }
            else if ('selection_file' in jsonResponse){
                showMessage("Selection saved", "File: " + jsonResponse.selection_file);
            }
            else {
                let classes2d = jsonResponse.classes2d;

                if (nonEmpty(classes2d)) {
                    let items = classes2d.items;
                    let n = items.length;
                    var total = 0;

                    classes2d_container = document.getElementById('classes2d_container');
                    classes2d_container.innerHTML = '<div id="classes2d_all" class="row col-12" style="vertical-align: top;"></div>';

                    drawClasses2d('classes2d_all', items, true, attrs.run_id);

                    $('#selectpicker-classes2d').find('option').remove();

                    let nRuns = classes2d.runs.length;
                    for (var i = 0; i < nRuns; ++i) {
                        let run = classes2d.runs[i];
                        //let selected = attrs.run_id == run.id ? 'selected' : '';
                        let optStr = `<option value="${run.id}"> ${run.label} </option>`;
                        $('#selectpicker-classes2d').append(optStr);
                    }
                    let selectedValue = classes2d.runs[attrs.run_id].id.toString();
                    $('#selectpicker-classes2d').selectpicker('refresh');
                    $('#selectpicker-classes2d').val(selectedValue);
                    $('#selectpicker-classes2d').selectpicker('refresh');

                    overlay_2d.hide();
                }
                else if ('defocus' in jsonResponse) {
                    var count = session_data == null ? 0 : session_data.resolution.length;
                    session_data = jsonResponse;
                    // TODO: Update Defocus plot with new values since last time
                    var new_count = session_data.resolution.length;
                    if (new_count > count) {
                        session_updatePlots();
                        // Show the last acquired micrograph
                        let micIds = session_data.micIds;
                        mic_card.loadMicData(nonEmpty(micIds) ? micIds[new_count - 1] : new_count);
                    }

                    if (session_data.session.status != "finished") {
                        setTimeout(session_reload, 60000);
                    }
                }
            }
        }
    );
    ajaxContent.fail(function(jqXHR, textStatus) {
      alert(" Request failed: " + textStatus );
    });
}  // function session_getData


function session_reload() {
    session_getData({result: 'micrographs'});
}


function session_resize(){
    /* Columns with data-col-wide/data-col-narrow switch their Bootstrap column
     * class with the window width. On narrow screens the CTF and polar plots
     * fill the first row and the GridSquare/Micrograph cards go below. */
    const width = window.innerWidth || document.documentElement.clientWidth ||
                  document.body.clientWidth;
    const attr = width < 2000 ? 'data-col-narrow' : 'data-col-wide';
    document.querySelectorAll('[data-col-wide]').forEach(function(el) {
        el.className = el.getAttribute(attr);
    });

    //var canvas = document.getElementById("canvas_micrograph");
    var w = $("#canvas_micrograph").width();
    var h = Math.round(w / canvas_ratio);
    $("#canvas_micrograph").height(h);
}


function session_setCounter(container, value){
    let strValue = nonEmpty(value) ? value.toString() : '';
    document.getElementById(container).innerHTML = strValue;
}

function session_updateCounters(){
    let stats = session_data.stats;
    let nMovies = stats.movies.count;
    let nCtfs = stats.ctfs.count;

    if (stats.movies.first > 0) {
       first = stats.movies.first;
       last = stats.movies.last;
    } else {
       first = stats.ctfs.first;
       last = stats.ctfs.last;
    }

    session_timespan.first = first * 1000;
    session_timespan.step = (last - first) * 1000 / nMovies;

    session_setCounter('counter_imported', nMovies);
    //setCounter('counter_aligned', stats['numOfMics']);
    session_setCounter('ctf_count', nCtfs);

    // Picked particle coordinates
    session_setCounter('counter_picked', stats.coordinates.count);
    // Rate as "N / unit", or empty when it can not be computed (e.g. 0 hours)
    function rate(n, d, unit, icon) {
        let r = n / d;
        if (!isFinite(r))
            return "";
        let prefix = icon ? '<i class="fas fa-tachometer-alt"></i> ' : '';
        return prefix + Math.round(r) + " / " + unit;
    }
    session_setCounter('diff_picked', rate(stats.coordinates.count, nCtfs, 'mic'));

    let ctfDiff = nCtfs - nMovies;
    session_setCounter('ctf_diff', ctfDiff ? ctfDiff : '');
    session_setCounter('ctf_speed', rate(nCtfs, stats.ctfs.hours, 'h', true));
    session_setCounter('imported_tag', rate(nMovies, stats.movies.hours, 'h', true));

    let extra = session_data.session.extra;
    let otf = extra.otf;
    if (otf.processes)
        session_setCounter('label_processes', otf.processes.length);
    session_setCounter('label_updated', extra.updated);
}

function session_updatePlots() {

    session_updateCounters();

    if (session_plots == null)  // Create new plots
    {
        var config = {
            color: '#852999',
            label: 'Defocus',
            suffix: 'µm',
            maxY: 0.0,
            startX: session_timespan.first,
            stepX: session_timespan.step
        }

        var data = [];
        session_plots = {};
        var data_defocus = [];
        var data_resolution = [];
        var tsInc = config.startX;
        var date, gs;

        gsLines = [];

        var lastGs = null;

        for (var i = 0; i < session_data.defocusAngle.length; ++i) {

            var angle = session_data.defocusAngle[i];
            if (angle < 0)
                angle = 360 + angle;
            const a = session_data.astigmatism[i];
            if (a > config.maxY)
                config.maxY = a;
            data.push([angle, a])
            var ts = i < session_data.timestamps.length ? session_data.timestamps[i] : tsInc;

            date = new Date(ts)
            gs = session_data.gridsquares[i];
            if (gs !== lastGs) {
                lastGs = gs;
                gsLines.push({color: 'gray', value: date, width: 1});
            }

            data_defocus.push([ts, session_data.defocus[i]]);
            data_resolution.push([ts, session_data.resolution[i]])
            tsInc += config.stepX;
        }
        config.maxY = config.maxY + (config.maxY * 0.1)
        session_plots.defocus = create_hc_defocus_series('defocus_plot', {
            points: data_defocus,
            lines: gsLines,
            micIds: session_data.micIds,
            min: Math.min(...session_data.defocus),
            max: Math.max(...session_data.defocus)
        }, );
        session_plots.defocusHist = create_hc_defocus_histogram('defocus_hist1', session_data.defocus, 70);

        //session_plots.resolution = create_hc_series('resolution_plot', data_resolution, config);
        session_plots.resolution = create_hc_resolution_series('resolution_plot', {
            points: data_resolution,
            lines: gsLines,
            micIds: session_data.micIds,
            min: Math.min(...session_data.resolution),
            max: Math.max(...session_data.resolution)
        });

        session_plots.resolutionHist = create_hc_resolution_histogram('resolution_hist1', session_data.resolution, 70);

        config.color = '#55D8C1';
        config.maxY = 0.2;
        session_plots.polarAll = create_hc_polar('polar1', data, 'Azimuth (all)', config);
        session_plots.polar10 = create_hc_polar('polar4', data.slice(Math.round(data.length * 0.9)),
                        'Azimuth (last 10%)', config);
    }
    else {  // update existing plots
        // session_plots.defocus.series[0].setData(session_data.defocus);
        // session_plots.defocusHist = create_hc_defocus_histogram('defocus_hist1', session_data.defocus, 70);
        // session_plots.resolution.series[0].setData(session_data.resolution);
        // session_plots.resolutionHist = create_hc_resolution_histogram('resolution_hist1', session_data.resolution, 70);
        //
    }
}


function session_get2DClasses(){
    overlay_2d.show("Loading 2D classes...");
    requestSessionData({result: 'classes2d'});
}


function formatBytes(a,b=2){if(!+a)return"0 Bytes";const c=0>b?0:b,d=Math.floor(Math.log(a)/Math.log(1024));return`${parseFloat((a/Math.pow(1024,d)).toFixed(c))} ${["Bytes","KiB","MiB","GiB","TiB","PiB","EiB","ZiB","YiB"][d]}`}


function create_hc_data_plot(containerId, data_usage_series) {
    var minTs = data_usage_series[0].data[0][0];
    var maxTs = 0;

    for (var i = 0; i < data_usage_series.length; ++i) {
        var data = data_usage_series[i].data;
        var sum = 0;
        for (var j = 0; j < data.length; j++) {
            minTs = Math.min(minTs, data[j][0]);
            maxTs = Math.max(maxTs, data[j][0]);
            sum += data[j][1];
            data[j][1] = sum;
        }
    }

    var oneDay = 24 * 3600 * 1000;
    var days = (maxTs - minTs) / oneDay;
    var interval = days < 30 ? 7 : 14;

    return Highcharts.chart(containerId, {
        title: {
            text: '',
            align: 'left'
        },
        subtitle: {
            text: 'Accumulated data per scope',
            align: 'left'
        },
         xAxis: {
            tickInterval: interval * oneDay,
            type: 'datetime',
            tickWidth: 0,
            gridLineWidth: 1,
            labels: {
                align: 'left',
                x: 3,
                y: -3
            }
        },
        yAxis: [{ // left y axis
            title: {
                text: null
            },
            labels: {
                align: 'left',
                x: -10,
                y: 16,
                formatter: function () { return formatBytes(this.value) }
            },
            showFirstLabel: false
        }, { // right y axis
            linkedTo: 0,
            gridLineWidth: 0,
            opposite: true,
            title: {
                text: null
            },
            labels: {
                align: 'right',
                x: -3,
                y: 16,
                formatter: function () { return formatBytes(this.value) }
            },
            showFirstLabel: false
        }],
        tooltip: {
            shared: true,
            crosshairs: true,
            pointFormatter: function () {
                return '<br/><span style="font-size:11px; font-width: bold;color: ' + this.series.color + '">' + this.series.name
                    + ': </span><span style="font-size:11px;">' + formatBytes(this.y) + '</span>';
            },
            useHTML: true
        },

        plotOptions: {
            series: {
                marker: {
                    lineWidth: 1
                }
            }
        },
        series: data_usage_series
    });
}

function create_hc_sessions_time(containerId, data, config) {
    //var dates = ["2019-06-01", "2019-07-01", "2021-08-01"],
    //frequencies = [2, 6, 12];
    var columnsColor = getObjectValue(config, 'columnsColor', null);
    var splineColor = getObjectValue(config, 'splineColor', '#4d4d4d');
    var yAxis = null;

    // We can have one or two yAxis
    if (config.yAxis.length > 1){
        yAxis = [{min: 0, title: {text: config.yAxis[0]}},
                 {min: 0, title: {text: config.yAxis[1]}, opposite: true}];
    }
    else {
        yAxis = {
            min: 0,
            title: {text: config.yAxis[0]},
            labels: {
                style: {
                    fontWeight: 'bold',
                    fontSize: "14px"
                }
            }
        };
    }

    var series = [
          {
              name: config.dataNames[0],
              type: 'column',
              showInLegend: true,
              color: columnsColor,
              data: (function() {
                  return data.map(function(point) {
                    return [Date.parse(point[0]), point[1]];
                  });
              })()
          }];

    if (config.yAxis.length > 1) {
         series.push({
              name: config.dataNames[1],
              type: 'spline',
              yAxis: config.yAxis.length > 1 ? 1 : 0,
              showInLegend: true,
              color: splineColor,
              data: (function() {
                  return data.map(function(point) {
                    return [Date.parse(point[0]), point[2]];
                  });
              })()
          });
    }

    Highcharts.chart(containerId, {
      title: {
        text: config.title
      },
      xAxis: {
        type: 'datetime',
        ordinal: true,
          labels: {
                style: {
                    fontWeight: 'bold',
                    fontSize: "14px"
                }
            },
         tickPositioner: function() {
          return data.map(function(point) {
            return Date.parse(point[0]);
          });
        }
      },
      yAxis: yAxis,
      plotOptions: {
        column: {
          pointPadding: 0.2,
          borderWidth: 0
        }
      },
      series: series

});

} // function hc_create_sessions_time

function create_hc_sessions_histogram(containerId, data) {
    Highcharts.chart(containerId, {
    title: {
        text: 'Images per Session'
    },

    xAxis: {
        title: { text: 'Images' },
        alignTicks: true
    },

    yAxis: {
        title: { text: 'Sessions' }
    },

    plotOptions: {
        histogram: {
            accessibility: {
                point: {
                    valueDescriptionFormat: '{index}. {point.x} to {point.x2}, {point.y}.'
                }
            }
        }
    },

    series: [{
        name: 'Number of Images',
        type: 'histogram',
        data: data,
        baseSeries: 's1',
        id: 's1',
        showInLegend: false
    }]
});
} // function hc_create_histogram


function create_hc_motionplot() {
    var seriesData = [[100, 29.9], [150,71.5], [300,106.4]];
    var plotLines = [];
    var step = 100;
    var N = 500;

    for (var i = 0; i <= N; i+=step) {
    		plotLines.push({
        	value: i, // Value of where the line will appear
          width: 1 // Width of the line
        });
    }

    Highcharts.chart(containerId, {
        chart: {
        //height: 700,
            style: "dash",
    		height: "100%",
        //margin: 50
        },
        xAxis: {
        		min: 0,
            max: N,
            tickInterval: step,
            plotLines: plotLines
        },
        yAxis: {
        		min: 0,
            max: N,
            tickInterval: step,
        },

        series: [{
            data: seriesData
        }]
    });
} // function create_hc_motionplot



function create_hc_preprocessing(containerId, batches, series) {
    Highcharts.chart(containerId, {
        chart: {
            type: 'column',
        },
        title: {
            text: undefined
        },
        xAxis: {
            categories: batches
        },
        yAxis: {
            min: 0,
            title: {
                text: 'Seconds'
            },
            stackLabels: {
                enabled: true
            }
        },
        // legend: {
        //     align: 'left',
        //     x: 70,
        //     verticalAlign: 'top',
        //     y: 70,
        //     floating: true,
        //     backgroundColor:
        //         Highcharts.defaultOptions.legend.backgroundColor || 'white',
        //     borderColor: '#CCC',
        //     borderWidth: 1,
        //     shadow: false
        // },
        tooltip: {
            headerFormat: '<b>{category}</b><br/>',
            pointFormat: '{series.name}: {point.y}<br/>Total: {point.stackTotal}'
        },
        plotOptions: {
            column: {
                stacking: 'normal',
                dataLabels: {
                    enabled: true
                }
            }
        },
        series: series
    });
}

function create_pl_ctfplot(containerId, ctfvalues) {
     var data = [];
     for (i = 1; i <= 4; i++) {
         data.push({
          x: ctfvalues[0],
          y: ctfvalues[i],
          mode: 'lines',
          connectgaps: true
        });
     }

    // var data = [trace, trace2, trace3];

    var layout = {
        showlegend: true,
        autoscale: true,
        margin: {'t': 0, 'l': 10, 'r': 50},
    };

    Plotly.newPlot(containerId, data, layout);

} // function create_pl_ctfplot

function create_hc_fscplot(containerId, fscSeries){
    Highcharts.chart(containerId, {

        title: {
            text: 'Fourier Shell Correlation',
            align: 'left'
        },

        yAxis: {
            title: { text: 'FSC' },     
            min: -0.25,
            max: 1.25,       
            plotLines: [
                { value: 0.5, dashStyle: 'Dash', color: '#999', width: 1 },
                { value: 0.143, dashStyle: 'Dash', color: '#999', width: 1 }
            ]
        },

        xAxis: {
            type: 'linear',
            title: { text: 'Resolution (Å)' },
            reversed: true
        },

        legend: {
            layout: 'vertical',
            align: 'right',
            verticalAlign: 'middle'
        },

        tooltip: {
            formatter: function () {
                return '<b>' + this.series.name + '</b><br/>' +
                    'Resolution: ' + Highcharts.numberFormat(this.point.x, 2) + ' Å<br/>' +
                    'FSC: ' + Highcharts.numberFormat(this.point.y, 3);
            }
        },

        plotOptions: {
            series: {
                label: {
                    connectorAllowed: false
                }
            }
        },
        series: fscSeries,
        responsive: {
            rules: [{
                condition: {
                    maxWidth: 500
                },
                chartOptions: {
                    legend: {
                        layout: 'horizontal',
                        align: 'center',
                        verticalAlign: 'bottom'
                    }
                }
            }]
        }

    });

}


// ---------------------------------------------------------------------------
// Puck canvas visualization
// ---------------------------------------------------------------------------

/**
 * Canvas visualization for a puck and its gridbox slots.
 */
class PuckCanvasView {

    static DEFAULT_LAYOUT = [2, 3, 4, 3];

    static COLOR_UNUSED = '#adb5bd';
    static COLOR_USED = '#28a745';
    static COLOR_RESERVED = '#fd7e14';
    static COLOR_SHIPPING = '#6f42c1';
    static COLOR_PUCK_DEFAULT = '#d3d3d3';

    /**
     * @param {HTMLCanvasElement|string} canvas - canvas element or id
     * @param {object} options
     * @param {string} [options.puckColor]
     * @param {number} [options.maxGridboxes]
     * @param {object} [options.gridboxes] - map position -> gridbox data
     * @param {number} [options.puckId]
     * @param {function(number, boolean): void} [options.onGridboxClick]
     * @param {number[]} [options.layout] - slots per row
     */
    constructor(canvas, options) {
        options = options || {};
        this.canvas = typeof canvas === 'string'
            ? document.getElementById(canvas)
            : canvas;
        if (!this.canvas) {
            throw new Error('PuckCanvasView: canvas not found');
        }

        this.ctx = this.canvas.getContext('2d');
        this.puckColor = options.puckColor || PuckCanvasView.COLOR_PUCK_DEFAULT;
        this.maxGridboxes = options.maxGridboxes || 12;
        this.gridboxes = options.gridboxes || {};
        this.puckId = options.puckId;
        this.onGridboxClick = options.onGridboxClick || function () {};
        this.layout = options.layout || PuckCanvasView.DEFAULT_LAYOUT;

        this._displaySize = 0;
        this._puckRadius = 0;
        this._gridboxRadius = 0;
        this._slots = [];
        this._hoverPosition = null;
        this._tooltip = null;

        this._onClick = this._handleClick.bind(this);
        this._onMove = this._handleMove.bind(this);
        this._onLeave = this._handleLeave.bind(this);

        this.canvas.addEventListener('click', this._onClick);
        this.canvas.addEventListener('mousemove', this._onMove);
        this.canvas.addEventListener('mouseleave', this._onLeave);

        this._resize();
        this.draw();
    }

    static normalizeGridboxes(gridboxes) {
        var normalized = {};
        if (!gridboxes) {
            return normalized;
        }
        for (var key in gridboxes) {
            if (gridboxes.hasOwnProperty(key)) {
                normalized[parseInt(key, 10)] = gridboxes[key];
            }
        }
        return normalized;
    }

    static darkenColor(color) {
        var probe = document.createElement('span');
        probe.style.display = 'none';
        probe.style.color = color || PuckCanvasView.COLOR_PUCK_DEFAULT;
        document.body.appendChild(probe);
        var rgb = window.getComputedStyle(probe).color;
        document.body.removeChild(probe);

        var parts = rgb.match(/\d+/g);
        if (!parts || parts.length < 3) {
            return '#888888';
        }
        var factor = 0.62;
        var r = Math.max(0, Math.floor(parseInt(parts[0], 10) * factor));
        var g = Math.max(0, Math.floor(parseInt(parts[1], 10) * factor));
        var b = Math.max(0, Math.floor(parseInt(parts[2], 10) * factor));
        return 'rgb(' + r + ', ' + g + ', ' + b + ')';
    }

    setGridboxes(gridboxes) {
        this.gridboxes = PuckCanvasView.normalizeGridboxes(gridboxes);
        this.draw();
    }

    refreshLayout() {
        this._resize();
        this.draw();
    }

    setPuckColor(color) {
        this.puckColor = color || PuckCanvasView.COLOR_PUCK_DEFAULT;
        this.draw();
    }

    destroy() {
        this.canvas.removeEventListener('click', this._onClick);
        this.canvas.removeEventListener('mousemove', this._onMove);
        this.canvas.removeEventListener('mouseleave', this._onLeave);
        this._hideTooltip();
        if (this._tooltip && this._tooltip.parentNode) {
            this._tooltip.parentNode.removeChild(this._tooltip);
        }
        this._tooltip = null;
    }

    _ensureTooltip() {
        if (this._tooltip) {
            return;
        }
        this._tooltip = document.createElement('div');
        this._tooltip.className = 'puck-canvas-tooltip';
        this._tooltip.style.cssText =
            'position:fixed;display:none;z-index:1060;padding:6px 10px;' +
            'font-size:0.95rem;font-weight:500;color:#fff;background:#212529;' +
            'border-radius:4px;pointer-events:none;white-space:nowrap;' +
            'box-shadow:0 2px 8px rgba(0,0,0,0.2);';
        document.body.appendChild(this._tooltip);
    }

    _gridboxLabel(position) {
        var gridbox = this._getGridbox(position);
        if (!gridbox) {
            return 'Slot ' + position;
        }
        var label = gridbox.gridbox_label || gridbox.label || gridbox.sample;
        if (label === undefined || label === null || String(label).trim() === '') {
            return 'Slot ' + position;
        }
        return String(label);
    }

    _showTooltip(text, clientX, clientY) {
        this._ensureTooltip();
        this._tooltip.textContent = text;
        this._tooltip.style.display = 'block';
        this._tooltip.style.left = (clientX + 14) + 'px';
        this._tooltip.style.top = (clientY + 14) + 'px';
    }

    _hideTooltip() {
        if (this._tooltip) {
            this._tooltip.style.display = 'none';
        }
    }

    _resize() {
        var size = this.canvas.clientWidth || parseInt(this.canvas.getAttribute('width'), 10) || 420;
        var dpr = window.devicePixelRatio || 1;
        this.canvas.width = Math.floor(size * dpr);
        this.canvas.height = Math.floor(size * dpr);
        this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        this._displaySize = size;
        this._puckRadius = size / 2 - 12;
        this._gridboxRadius = this._puckRadius * 0.162;
        this._computeSlots();
    }

    _getGridbox(position) {
        var key = parseInt(position, 10);
        return this.gridboxes[key] || this.gridboxes[String(key)] || null;
    }

    _gridboxFillColor(position) {
        var gridbox = this._getGridbox(position);
        if (!gridbox) {
            return PuckCanvasView.COLOR_UNUSED;
        }
        var status = String(gridbox.status || '').toLowerCase();
        if (status === 'reserved') {
            return PuckCanvasView.COLOR_RESERVED;
        }
        if (status === 'shipping') {
            return PuckCanvasView.COLOR_SHIPPING;
        }
        return PuckCanvasView.COLOR_USED;
    }

    _buildLayoutSlots() {
        var slots = [];
        var position = 1;
        for (var row = 0; row < this.layout.length && position <= this.maxGridboxes; row++) {
            var count = this.layout[row];
            for (var col = 0; col < count && position <= this.maxGridboxes; col++) {
                slots.push({
                    position: position,
                    row: row,
                    col: col,
                    colsInRow: count
                });
                position += 1;
            }
        }
        return slots;
    }

    _computeSlots() {
        var cx = this._displaySize / 2;
        var cy = this._displaySize / 2;
        var rowCount = this.layout.length;
        var rowYs = [];
        var inner = this._puckRadius - this._gridboxRadius - 8;
        var top = cy - inner * 0.72;
        var step = (inner * 1.44) / Math.max(rowCount - 1, 1);

        for (var r = 0; r < rowCount; r++) {
            rowYs.push(top + r * step);
        }

        var maxCols = Math.max.apply(null, this.layout);
        var colStep = (inner * 1.5) / Math.max(maxCols - 1, 1);

        this._slots = [];
        var layoutSlots = this._buildLayoutSlots();

        for (var i = 0; i < layoutSlots.length; i++) {
            var slot = layoutSlots[i];
            var x = cx + (slot.col - (slot.colsInRow - 1) / 2) * colStep;
            var y = rowYs[slot.row];
            this._slots.push({
                position: slot.position,
                x: x,
                y: y,
                r: this._gridboxRadius
            });
        }
    }

    _canvasPoint(event) {
        var rect = this.canvas.getBoundingClientRect();
        var scaleX = this._displaySize / rect.width;
        var scaleY = this._displaySize / rect.height;
        return {
            x: (event.clientX - rect.left) * scaleX,
            y: (event.clientY - rect.top) * scaleY
        };
    }

    _hitTest(x, y) {
        for (var i = 0; i < this._slots.length; i++) {
            var slot = this._slots[i];
            var dx = x - slot.x;
            var dy = y - slot.y;
            if (Math.sqrt(dx * dx + dy * dy) <= slot.r + 2) {
                return slot.position;
            }
        }
        return null;
    }

    _handleClick(event) {
        var pt = this._canvasPoint(event);
        var position = this._hitTest(pt.x, pt.y);
        if (position === null) {
            return;
        }
        var hasGridbox = this._getGridbox(position) !== null;
        this.onGridboxClick(position, hasGridbox);
    }

    _handleLeave() {
        this._hoverPosition = null;
        this.canvas.style.cursor = 'default';
        this._hideTooltip();
        this.draw();
    }

    _handleMove(event) {
        var pt = this._canvasPoint(event);
        var position = this._hitTest(pt.x, pt.y);
        if (position !== this._hoverPosition) {
            this._hoverPosition = position;
            this.canvas.style.cursor = position !== null ? 'pointer' : 'default';
            this.draw();
        }
        if (position !== null) {
            var label = this._gridboxLabel(position);
            if (label) {
                this._showTooltip(label, event.clientX, event.clientY);
            } else {
                this._hideTooltip();
            }
        } else {
            this._hideTooltip();
        }
    }

    draw() {
        if (!this._displaySize) {
            this._resize();
        }

        var ctx = this.ctx;
        var size = this._displaySize;
        var cx = size / 2;
        var cy = size / 2;

        ctx.clearRect(0, 0, size, size);

        var fill = this.puckColor || PuckCanvasView.COLOR_PUCK_DEFAULT;
        var stroke = PuckCanvasView.darkenColor(fill);

        ctx.beginPath();
        ctx.arc(cx, cy, this._puckRadius, 0, Math.PI * 2);
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.lineWidth = 4;
        ctx.strokeStyle = stroke;
        ctx.stroke();

        for (var i = 0; i < this._slots.length; i++) {
            var slot = this._slots[i];
            var color = this._gridboxFillColor(slot.position);
            var isHover = this._hoverPosition === slot.position;

            ctx.beginPath();
            ctx.arc(slot.x, slot.y, slot.r, 0, Math.PI * 2);
            ctx.fillStyle = color;
            ctx.fill();
            ctx.lineWidth = isHover ? 2.5 : 1.5;
            ctx.strokeStyle = isHover ? '#212529' : '#ffffff';
            ctx.stroke();

            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold ' + Math.max(9, Math.round(slot.r * 1.1)) + 'px sans-serif';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(String(slot.position), slot.x, slot.y);
        }
    }
}